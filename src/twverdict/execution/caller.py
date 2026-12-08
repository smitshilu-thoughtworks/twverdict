"""One model call with retries, backoff, endpoint rotation and failover."""

from __future__ import annotations

import threading
import time
from dataclasses import dataclass
from typing import Any

import httpx

from twverdict.config.secrets import SECRETS
from twverdict.execution.retry import AUTH_STATUS, RetryPolicy, is_retryable_status
from twverdict.providers.adapters import ChatPrompt, Completion, ResponseShapeError
from twverdict.providers.pool import NoUsableEndpointError
from twverdict.providers.registry import ModelRuntime


class Interrupted(Exception):
    """The run is shutting down; this call was not (fully) made and is not recorded."""


@dataclass
class CallOutcome:
    completion: Completion | None
    latency_ms: float | None
    attempts: int
    endpoint: str | None
    error: str | None = None


def _snippet(resp: httpx.Response) -> str:
    try:
        text = resp.text[:300]
    except Exception:  # noqa: BLE001 - body may be undecodable
        text = "<unreadable body>"
    return SECRETS.scrub(text.replace("\n", " "))


def call_model(
    runtime: ModelRuntime,
    prompt: ChatPrompt,
    params: dict[str, Any],
    policy: RetryPolicy,
    stop: threading.Event,
) -> CallOutcome:
    pool, adapter = runtime.pool, runtime.adapter
    last_error = "no attempt made"
    endpoint_id: str | None = None
    attempt = 0

    def backoff_sleep(response: httpx.Response | None = None) -> None:
        if stop.wait(policy.delay_for(attempt, response)):
            raise Interrupted()

    while attempt < policy.max_attempts:
        if stop.is_set():
            raise Interrupted()
        attempt += 1
        ep, wait = pool.acquire()  # raises NoUsableEndpointError if all keys are dead
        endpoint_id = ep.id
        if wait > 0 and stop.wait(wait):
            raise Interrupted()

        spec = adapter.build_request(ep.config, prompt, params)
        request = ep.client.build_request(
            spec.method, spec.url, json=spec.json, headers={**ep.config.headers, **spec.headers}
        )
        started = time.perf_counter()
        try:
            response = ep.client.send(request, auth=ep.auth)
        except httpx.HTTPStatusError as exc:  # raised by OAuth2 token fetch
            pool.mark_auth_failed(ep, exc.response.status_code)
            last_error = f"{ep.id}: token request failed ({exc.response.status_code})"
            continue
        except httpx.TransportError as exc:
            pool.mark_other_error(ep)
            last_error = f"{ep.id}: {type(exc).__name__}: {SECRETS.scrub(str(exc))}"
            backoff_sleep()
            continue
        latency_ms = (time.perf_counter() - started) * 1000
        status = response.status_code

        if 200 <= status < 300:
            try:
                completion = adapter.parse_response(response.json())
            except (ValueError, ResponseShapeError) as exc:
                pool.mark_other_error(ep)
                last_error = f"{ep.id}: malformed response: {exc}"
                backoff_sleep()
                continue
            pool.mark_success(ep, completion.tokens_in, completion.tokens_out)
            return CallOutcome(completion, latency_ms, attempt, ep.id)

        if status in AUTH_STATUS:
            pool.mark_auth_failed(ep, status)
            last_error = f"{ep.id}: HTTP {status} (endpoint disabled)"
            continue  # next acquire() fails over, or raises if none are left

        if status == 429:
            cooldown = policy.delay_for(attempt, response)
            pool.mark_rate_limited(ep, cooldown)
            last_error = f"{ep.id}: HTTP 429 rate limited"
            continue  # acquire() picks a ready endpoint or waits out the cooldown

        if is_retryable_status(status):
            pool.mark_server_error(ep)
            last_error = f"{ep.id}: HTTP {status}: {_snippet(response)}"
            backoff_sleep(response)
            continue

        pool.mark_other_error(ep)
        return CallOutcome(None, latency_ms, attempt, ep.id, f"HTTP {status}: {_snippet(response)}")

    return CallOutcome(None, None, attempt, endpoint_id, f"gave up after {attempt} attempts: {last_error}")


__all__ = ["CallOutcome", "Interrupted", "NoUsableEndpointError", "call_model"]
