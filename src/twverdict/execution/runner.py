"""The threaded runner shared by ``judge`` and ``eval``.

* ``ThreadPoolExecutor`` with a configurable worker count.
* Per-model ``BoundedSemaphore`` so each provider gets its own concurrency limit.
* Response cache lookups before any network call.
* Every finished call is checkpointed from the main thread (single writer).
* Ctrl-C: stop starting new calls, let in-flight calls finish and be
  checkpointed, then return with ``interrupted=True``. A second Ctrl-C aborts.
"""

from __future__ import annotations

import threading
from collections.abc import Callable
from concurrent.futures import Future, ThreadPoolExecutor, as_completed
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

from twverdict.config.schema import ParseConfig
from twverdict.core.redact import Redactor
from twverdict.execution.caller import Interrupted, call_model
from twverdict.execution.parsing import parse_response
from twverdict.execution.retry import RetryPolicy
from twverdict.execution.tasks import WorkItem
from twverdict.providers.pool import NoUsableEndpointError
from twverdict.providers.registry import Registry
from twverdict.storage.cache import ResponseCache
from twverdict.storage.checkpoint import Checkpoint

ProgressFn = Callable[[int, int, dict[str, Any]], None]


@dataclass
class RunOutcome:
    results: list[dict[str, Any]] = field(default_factory=list)
    interrupted: bool = False
    fatal_error: str | None = None
    skipped: int = 0  # items already present in the checkpoint (resume)


class Runner:
    def __init__(
        self,
        registry: Registry,
        *,
        labels: list[str],
        parse: ParseConfig,
        cache: ResponseCache,
        checkpoint: Checkpoint,
        policy: RetryPolicy,
        workers: int,
        redactor: Redactor | None = None,
        raw_sink: Callable[[dict[str, Any]], None] | None = None,
        progress: ProgressFn | None = None,
    ):
        self.registry = registry
        self.labels = labels
        self.parse_cfg = parse
        self.cache = cache
        self.checkpoint = checkpoint
        self.policy = policy
        self.workers = workers
        self.redactor = redactor or Redactor()
        self.raw_sink = raw_sink
        self.progress = progress
        self._stop = threading.Event()

    def request_stop(self) -> None:
        """Ask the run to wind down gracefully (what Ctrl-C does)."""
        self._stop.set()

    @property
    def stopping(self) -> bool:
        return self._stop.is_set()

    # ----------------------------------------------------------------- worker

    def _acquire_slot(self, sem: threading.BoundedSemaphore) -> None:
        while not sem.acquire(timeout=0.1):
            if self._stop.is_set():
                raise Interrupted()

    def _execute(self, item: WorkItem) -> dict[str, Any]:
        if self._stop.is_set():
            raise Interrupted()
        runtime = self.registry[item.judge.model]
        base = {
            "record_id": item.record_id,
            "judge_id": item.judge.id,
            "model": item.judge.model,
            "repeat": item.judge.repeat,
            "params": item.judge.params,
            "cache_key": item.cache_key,
        }

        cached = self.cache.get(item.cache_key)
        raw: Any = None
        if cached is not None:
            text = cached["text"]
            call = {
                "tokens_in": cached.get("tokens_in", 0),
                "tokens_out": cached.get("tokens_out", 0),
                "latency_ms": cached.get("latency_ms"),
                "attempts": 0,
                "endpoint": cached.get("endpoint"),
                "cached": True,
            }
        else:
            self._acquire_slot(runtime.semaphore)
            try:
                outcome = call_model(runtime, item.prompt, item.judge.params, self.policy, self._stop)
            finally:
                runtime.semaphore.release()
            if outcome.completion is None:
                return {
                    **base,
                    "status": "error",
                    "label": None,
                    "reasoning": None,
                    "response_text": None,
                    "error": outcome.error,
                    "tokens_in": 0,
                    "tokens_out": 0,
                    "latency_ms": outcome.latency_ms,
                    "attempts": outcome.attempts,
                    "endpoint": outcome.endpoint,
                    "cached": False,
                }
            c = outcome.completion
            text, raw = c.text, c.raw
            call = {
                "tokens_in": c.tokens_in,
                "tokens_out": c.tokens_out,
                "latency_ms": outcome.latency_ms,
                "attempts": outcome.attempts,
                "endpoint": outcome.endpoint,
                "cached": False,
            }
            self.cache.put(
                item.cache_key,
                {
                    "text": self.redactor.text(text),
                    "tokens_in": c.tokens_in,
                    "tokens_out": c.tokens_out,
                    "latency_ms": outcome.latency_ms,
                    "endpoint": outcome.endpoint,
                },
            )

        parsed = parse_response(text, self.labels, self.parse_cfg)
        return {
            **base,
            **call,
            "status": "ok" if parsed.ok else "parse_failure",
            "label": parsed.label,
            "reasoning": parsed.reasoning,
            "response_text": text,
            "error": parsed.error,
            "_raw": raw,
        }

    # -------------------------------------------------------------- main loop

    def run(self, items: list[WorkItem], done_keys: set[tuple[str, str]] | None = None) -> RunOutcome:
        done_keys = done_keys or set()
        todo = [it for it in items if it.key not in done_keys]
        outcome = RunOutcome(skipped=len(items) - len(todo))
        total, finished = len(todo), 0
        if not todo:
            return outcome
        handled: set[Future[dict[str, Any]]] = set()

        def handle(fut: Future[dict[str, Any]]) -> None:
            nonlocal finished
            if fut in handled or fut.cancelled():
                return
            handled.add(fut)
            exc = fut.exception()
            if isinstance(exc, Interrupted):
                return
            if isinstance(exc, NoUsableEndpointError):
                outcome.fatal_error = outcome.fatal_error or str(exc)
                self._stop.set()
                return
            item = futures[fut]
            if exc is not None:
                result = {
                    "record_id": item.record_id,
                    "judge_id": item.judge.id,
                    "model": item.judge.model,
                    "repeat": item.judge.repeat,
                    "params": item.judge.params,
                    "cache_key": item.cache_key,
                    "status": "error",
                    "label": None,
                    "error": f"internal error: {type(exc).__name__}: {exc}",
                    "tokens_in": 0,
                    "tokens_out": 0,
                    "latency_ms": None,
                    "cached": False,
                }
            else:
                result = fut.result()
            raw = result.pop("_raw", None)
            result["response_text"] = self.redactor.text(result.get("response_text"))
            result["reasoning"] = self.redactor.text(result.get("reasoning"))
            result["finished_at"] = datetime.now(UTC).isoformat(timespec="seconds")
            if raw is not None and self.raw_sink:
                self.raw_sink(
                    {"record_id": item.record_id, "judge_id": item.judge.id, "response": self.redactor.deep(raw)}
                )
            self.checkpoint.append(result)
            outcome.results.append(result)
            finished += 1
            if self.progress:
                self.progress(finished, total, result)

        with ThreadPoolExecutor(max_workers=self.workers, thread_name_prefix="twverdict") as pool:
            futures: dict[Future[dict[str, Any]], WorkItem] = {
                pool.submit(self._execute, it): it for it in todo
            }
            try:
                for fut in as_completed(futures):
                    handle(fut)
                    if self._stop.is_set():
                        for f in futures:
                            f.cancel()
            except KeyboardInterrupt:
                self._stop.set()
                outcome.interrupted = True
                for f in futures:
                    f.cancel()
                # Drain: in-flight calls finish and are checkpointed. Ctrl-C again to abort.
                for fut in as_completed([f for f in futures if not f.cancelled()]):
                    handle(fut)

        self.checkpoint.sync()
        if self._stop.is_set() and outcome.fatal_error is None:
            outcome.interrupted = True
        return outcome
