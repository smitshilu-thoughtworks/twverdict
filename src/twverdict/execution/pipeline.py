"""End-to-end orchestration of one run. The CLI is a thin layer over this.

load data -> expand work items -> (resume) -> run -> aggregate -> compare with
baseline -> gates -> write artifacts -> render dashboard (from artifacts only).
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

import httpx

from twverdict import __version__
from twverdict.config.loader import LoadedSuite, text_hash
from twverdict.config.secrets import SecretResolver
from twverdict.core.aggregate import aggregate_eval, aggregate_judge
from twverdict.core.compare import compare_runs
from twverdict.core.gates import GateResult, evaluate_gates
from twverdict.core.redact import Redactor
from twverdict.execution.retry import RetryPolicy
from twverdict.execution.runner import ProgressFn, Runner
from twverdict.execution.target import PromptRenderer
from twverdict.execution.tasks import JudgeSpec, expand_panel, make_item, target_judge
from twverdict.providers.registry import build_registry
from twverdict.storage.cache import ResponseCache
from twverdict.storage.checkpoint import Checkpoint
from twverdict.storage.datasets import Record, load_records
from twverdict.storage.runs import RunDir, RunNotFoundError, RunStore, utcnow

EXIT_OK, EXIT_GATE_FAILED, EXIT_CONFIG, EXIT_RUN_FAILED, EXIT_INTERRUPTED = 0, 1, 2, 3, 130


class RunError(Exception):
    pass


@dataclass
class RunOptions:
    command: str  # "eval" | "judge"
    mode: str | None = None  # judge: "label" | "score"
    resume: str | None = None
    render_dashboard: bool = True
    transport: httpx.BaseTransport | None = None  # tests inject httpx.MockTransport
    resolver: SecretResolver | None = None
    progress: ProgressFn | None = None
    on_runner: Callable[[Runner], None] | None = None  # tests use this to simulate Ctrl-C
    on_start: Callable[[RunDir, int], None] | None = None


@dataclass
class RunReport:
    run_dir: RunDir
    metrics: dict[str, Any]
    gates: list[GateResult] = field(default_factory=list)
    interrupted: bool = False
    fatal_error: str | None = None
    skipped: int = 0
    new_calls: int = 0

    @property
    def gates_passed(self) -> bool:
        return all(g.passed for g in self.gates)

    @property
    def exit_code(self) -> int:
        if self.fatal_error:
            return EXIT_RUN_FAILED
        if self.interrupted:
            return EXIT_INTERRUPTED
        return EXIT_OK if self.gates_passed else EXIT_GATE_FAILED


def _manifest(
    loaded: LoadedSuite,
    opts: RunOptions,
    run_id: str,
    judges: list[JudgeSpec],
    data_cfg: Any,
    data_path: Any,
    n_records: int,
) -> dict[str, Any]:
    cfg = loaded.config
    used = sorted({j.model for j in judges})
    return {
        "run_id": run_id,
        "suite": cfg.suite,
        "command": opts.command,
        "mode": opts.mode,
        "status": "running",
        "created_at": utcnow(),
        "finished_at": None,
        "config_hash": loaded.config_hash,
        "prompt_hash": text_hash(loaded.prompt.as_text()),
        "labels": cfg.labels,
        "models": {
            name: {
                "provider": cfg.models[name].provider,
                "model": cfg.models[name].model,
                "params": cfg.models[name].params,
                "endpoints": len(cfg.models[name].endpoints),
            }
            for name in used
        },
        "judges": [{"id": j.id, "model": j.model, "repeat": j.repeat, "params": j.params} for j in judges],
        "agreement": None if opts.command == "eval" else str(cfg.agreement),
        "baseline": cfg.baseline,
        "data_path": str(data_path),
        "id_field": data_cfg.id_field,
        "label_field": data_cfg.label_field or "label",
        "records": n_records,
        "workers": cfg.execution.workers,
        "twverdict_version": __version__,
    }


def _prices(loaded: LoadedSuite) -> dict[str, dict[str, float]]:
    return {n: m.price.model_dump() for n, m in loaded.config.models.items()}


def execute_run(loaded: LoadedSuite, opts: RunOptions) -> RunReport:
    cfg = loaded.config
    store = RunStore(loaded.storage_root)
    redactor = Redactor(cfg.redact)

    is_eval = opts.command == "eval"
    records, data_cfg, data_path = load_records(
        cfg.data,
        loaded.base_dir,
        store,
        need_gold=is_eval,
        need_prediction=opts.mode == "score",
    )

    if is_eval:
        judges = [target_judge(cfg.resolved_target(), cfg.models)]
    else:
        judges = expand_panel(cfg.resolved_panel(), cfg.models)

    # Resolve the baseline BEFORE creating this run, so 'latest' means the previous run.
    baseline_id, baseline_error = None, None
    if cfg.baseline and not opts.resume:
        try:
            baseline_id = store.resolve(cfg.baseline).id
        except RunNotFoundError as exc:
            baseline_error = str(exc)

    renderer = PromptRenderer(loaded.prompt, cfg.labels)
    template_hash = text_hash(loaded.prompt.as_text())
    items = []
    for rec in records:
        prompt = renderer.render(rec)
        for judge in judges:
            items.append(make_item(rec.id, judge, prompt, cfg.models[judge.model], template_hash))

    # Run directory: new, or resumed.
    if opts.resume:
        run_dir = store.resolve(opts.resume)
        previous = run_dir.manifest
        if previous.get("config_hash") != loaded.config_hash:
            raise RunError(
                f"cannot resume {run_dir.id}: the suite config or prompt changed since it started. "
                "Start a new run instead - unchanged calls are served from the cache."
            )
        if previous.get("command") != opts.command or previous.get("mode") != opts.mode:
            raise RunError(f"cannot resume {run_dir.id}: it was a '{previous.get('command')} {previous.get('mode') or ''}' run")
        run_dir.update_manifest(status="running", resumed_at=utcnow())
    else:
        run_id = store.new_run_id(cfg.suite, loaded.config_hash)
        run_dir = store.create(run_id)
        manifest = _manifest(loaded, opts, run_id, judges, data_cfg, data_path, len(records))
        manifest["baseline"] = baseline_id or cfg.baseline
        manifest["baseline_error"] = baseline_error
        run_dir.write_json("manifest.json", manifest)
        run_dir.write_text("config.yaml", loaded.snapshot_yaml())
        run_dir.write_text("prompt.txt", loaded.prompt.as_text())

    checkpoint = Checkpoint(run_dir.file("results.jsonl"))
    previous_results = checkpoint.load()
    valid_keys = {it.key: it.cache_key for it in items}
    previous_results = [
        r for r in previous_results
        if valid_keys.get((r["record_id"], r["judge_id"])) == r.get("cache_key")
    ]
    done = {(r["record_id"], r["judge_id"]) for r in previous_results}
    if opts.on_start:
        opts.on_start(run_dir, len(items) - len(done))

    raw_sink = Checkpoint(run_dir.file("raw/responses.jsonl"))
    cache = ResponseCache(store.root / "cache.sqlite", enabled=cfg.execution.cache)
    registry = build_registry(
        cfg,
        sorted({j.model for j in judges}),
        resolver=opts.resolver,
        transport=opts.transport,
    )
    try:
        runner = Runner(
            registry,
            labels=cfg.labels,
            parse=cfg.parse,
            cache=cache,
            checkpoint=checkpoint,
            policy=RetryPolicy.from_config(cfg.execution.retry),
            workers=cfg.execution.workers,
            redactor=redactor,
            raw_sink=raw_sink.append,
            progress=opts.progress,
        )
        if opts.on_runner:
            opts.on_runner(runner)
        outcome = runner.run(items, done)
        endpoint_usage = registry.endpoint_usage()
    finally:
        registry.close()
        cache.close()
        checkpoint.close()
        raw_sink.close()

    all_results = previous_results + outcome.results
    metrics = finalize_run(
        loaded, opts, run_dir, records, all_results, [j.id for j in judges], endpoint_usage, store
    )
    report = RunReport(
        run_dir=run_dir,
        metrics=metrics,
        gates=[GateResult(**g) for g in metrics.get("gates", [])],
        interrupted=outcome.interrupted,
        fatal_error=outcome.fatal_error,
        skipped=outcome.skipped,
        new_calls=len(outcome.results),
    )
    status = "failed" if report.fatal_error else "interrupted" if report.interrupted else "completed"
    run_dir.update_manifest(
        status=status,
        finished_at=utcnow(),
        error=report.fatal_error,
        gates_passed=report.gates_passed,
    )
    if opts.render_dashboard:
        from twverdict.dashboard.render import render_run

        render_run(run_dir, store)
    return report


def finalize_run(
    loaded: LoadedSuite,
    opts: RunOptions,
    run_dir: RunDir,
    records: list[Record],
    results: list[dict[str, Any]],
    judge_ids: list[str],
    endpoint_usage: list[dict[str, Any]],
    store: RunStore,
) -> dict[str, Any]:
    cfg = loaded.config
    redactor = Redactor(cfg.redact)
    if opts.command == "eval":
        rows, metrics = aggregate_eval(records, results, cfg.labels, _prices(loaded), redactor)
    else:
        rows, metrics = aggregate_judge(
            opts.mode or "label", records, results, judge_ids, cfg.labels,
            cfg.agreement, _prices(loaded), redactor,
        )
    metrics.update(
        run_id=run_dir.id,
        command=opts.command,
        mode=opts.mode,
        labels=cfg.labels,
        endpoints=endpoint_usage,
    )
    run_dir.write_jsonl("records.jsonl", rows)

    if opts.command == "judge" and opts.mode == "label":
        label_field = cfg.data.label_field or "label"
        labelled = [
            {**r["fields"], label_field: r["consensus"], "twverdict_support": round(r["support"], 4)}
            for r in rows if r["consensus_reached"]
        ]
        no_consensus = [
            {**r["fields"], "twverdict_votes": r["votes"],
             "twverdict_verdicts": {v["judge"]: v["label"] for v in r["verdicts"]}}
            for r in rows if not r["consensus_reached"]
        ]
        run_dir.write_jsonl("labelled.jsonl", labelled)
        run_dir.write_jsonl("no_consensus.jsonl", no_consensus)

    # Baseline comparison (stored as a summary; the dashboard recomputes full detail).
    baseline_metrics = None
    manifest = run_dir.manifest
    baseline_ref = manifest.get("baseline")
    if manifest.get("baseline_error"):
        metrics["comparison"] = {"baseline_id": baseline_ref, "error": manifest["baseline_error"]}
    elif baseline_ref:
        from twverdict.dashboard.model import load_run_view

        try:
            base_dir = store.resolve(baseline_ref)
            if base_dir.path != run_dir.path:
                run_dir.write_json("metrics.json", metrics)  # needed by load_run_view
                comparison = compare_runs(load_run_view(run_dir), load_run_view(base_dir))
                baseline_metrics = base_dir.read_json("metrics.json")
                flips = comparison["flips"]
                metrics["comparison"] = {
                    "baseline_id": base_dir.id,
                    "metric_deltas": comparison["metric_deltas"],
                    "flips": {k: len(flips[k]) for k in ("to_wrong", "to_right", "changed")},
                    "prompt_changed": comparison["prompt_changed"],
                }
        except (RunNotFoundError, FileNotFoundError) as exc:
            metrics["comparison"] = {"baseline_id": baseline_ref, "error": str(exc)}

    metrics["gates"] = [g.as_dict() for g in evaluate_gates(cfg.gates, metrics, baseline_metrics)]
    run_dir.write_json("metrics.json", metrics)
    return metrics
