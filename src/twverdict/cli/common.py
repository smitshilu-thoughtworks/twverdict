"""Shared CLI plumbing: option -> config override mapping, progress and summaries.

Every run flag maps to a config path, so anything settable on the command line
is also settable in the suite file (and the command line wins).
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from pathlib import Path
from typing import Any

import typer
from rich.console import Console
from rich.progress import BarColumn, MofNCompleteColumn, Progress, TextColumn, TimeRemainingColumn
from rich.table import Table

from twverdict.config.loader import ConfigError, LoadedSuite, load_suite, parse_override
from twverdict.config.secrets import install_log_scrubbing
from twverdict.execution.pipeline import EXIT_CONFIG, RunError, RunOptions, RunReport, execute_run
from twverdict.execution.target import PromptRenderError
from twverdict.storage.datasets import DataError
from twverdict.storage.runs import RunNotFoundError, RunStore

console = Console(stderr=True)
out = Console(soft_wrap=True)

DEFAULT_CONFIG = "twverdict.yaml"


def build_overrides(
    *,
    data: str | None = None,
    limit: int | None = None,
    workers: int | None = None,
    no_cache: bool = False,
    storage: str | None = None,
    baseline: str | None = None,
    agreement: str | None = None,
    sets: list[str] | None = None,
) -> dict[str, Any]:
    o: dict[str, Any] = {}
    if data is not None:
        o["data.path"] = data
        o["data.from_run"] = None
    if limit is not None:
        o["data.limit"] = limit
    if workers is not None:
        o["execution.workers"] = workers
    if no_cache:
        o["execution.cache"] = False
    if storage is not None:
        o["storage.path"] = storage
    if baseline is not None:
        o["baseline"] = baseline
    if agreement is not None:
        _, value = parse_override(f"agreement={agreement}")
        o["agreement"] = value
    for item in sets or []:
        key, value = parse_override(item)
        o[key] = value
    return o


def load_or_exit(config: Path, overrides: dict[str, Any]) -> LoadedSuite:
    try:
        return load_suite(config, overrides=overrides)
    except ConfigError as exc:
        console.print(f"[red]{exc}[/red]")
        raise typer.Exit(EXIT_CONFIG) from None


def storage_root(config: Path | None, storage: str | None) -> Path:
    """Where runs live, for commands that do not execute a suite (compare, render, runs)."""
    if storage:
        return Path(storage)
    if config and config.exists():
        try:
            return load_suite(config, check_secrets=False).storage_root
        except ConfigError:
            pass
    return Path(".twverdict")


def _progress_runner(opts: RunOptions, quiet: bool) -> tuple[RunOptions, Callable[[], None]]:
    if quiet:
        return opts, lambda: None
    progress = Progress(
        TextColumn("[bold]{task.description}"),
        BarColumn(),
        MofNCompleteColumn(),
        TextColumn("[dim]{task.fields[status]}"),
        TimeRemainingColumn(),
        console=console,
        transient=False,
    )
    state: dict[str, Any] = {"task": None, "fail": 0, "cached": 0}

    def on_start(run_dir: Any, todo: int) -> None:
        console.print(f"[dim]run[/dim] [bold]{run_dir.id}[/bold]  [dim]{run_dir.path}[/dim]")
        progress.start()
        state["task"] = progress.add_task("calls", total=max(todo, 1), status="")

    def on_progress(done: int, total: int, result: dict[str, Any]) -> None:
        if result.get("status") != "ok":
            state["fail"] += 1
        if result.get("cached"):
            state["cached"] += 1
        progress.update(
            state["task"], completed=done, total=total,
            status=f"{state['cached']} cached · {state['fail']} not ok",
        )

    opts.on_start = on_start
    opts.progress = on_progress
    return opts, progress.stop


def run_command(loaded: LoadedSuite, opts: RunOptions, quiet: bool) -> RunReport:
    logging.basicConfig(level=logging.WARNING)
    install_log_scrubbing()
    opts, stop_progress = _progress_runner(opts, quiet)
    try:
        report = execute_run(loaded, opts)
    except (DataError, PromptRenderError, RunError, RunNotFoundError) as exc:
        stop_progress()
        console.print(f"[red]error:[/red] {exc}")
        raise typer.Exit(EXIT_CONFIG) from None
    finally:
        stop_progress()
    print_summary(report)
    return report


# ----------------------------------------------------------------- summaries


def _fmt(key: str, value: Any) -> str:
    if value is None:
        return "—"
    if key.startswith("cost"):
        return f"${value:.4f}"
    if key.startswith("latency"):
        return f"{value:.0f} ms"
    if key.startswith("tokens") or key in {"records", "calls", "consensus_records", "no_consensus_records"}:
        return f"{int(value):,}"
    if key.endswith("f1"):
        return f"{value:.3f}"
    return f"{value * 100:.1f}%"


SUMMARY_KEYS = {
    "eval": ["accuracy", "macro_f1", "weighted_f1", "parse_failure_rate", "error_rate"],
    "label": ["coverage", "consensus_records", "no_consensus_records", "mean_judge_agreement", "parse_failure_rate"],
    "score": ["coverage", "accuracy", "macro_f1", "weighted_f1", "parse_failure_rate", "mean_judge_agreement"],
}
COMMON_KEYS = ["cost_total", "tokens_total", "latency_p50", "latency_p90", "latency_p99"]


def print_summary(report: RunReport) -> None:
    m = report.metrics
    kind = m.get("mode") or "eval"
    head = m.get("headline", {})
    deltas = (m.get("comparison") or {}).get("metric_deltas", {})
    table = Table(title=f"{report.run_dir.id}", title_justify="left", show_edge=False)
    table.add_column("metric")
    table.add_column("value", justify="right")
    if deltas:
        table.add_column(f"vs {m['comparison']['baseline_id']}", justify="right")
    for key in SUMMARY_KEYS.get(kind, []) + COMMON_KEYS:
        if key not in head:
            continue
        row = [key, _fmt(key, head[key])]
        if deltas:
            d = deltas.get(key)
            if d:
                color = {"better": "green", "worse": "red"}.get(d["direction"], "dim")
                sign = "+" if d["delta"] >= 0 else ""
                val = f"{sign}{d['delta'] * 100:.1f}pp" if not key.startswith(("cost", "latency", "tokens")) and not key.endswith("f1") else f"{sign}{d['delta']:.3f}"
                row.append(f"[{color}]{val}[/{color}]")
            else:
                row.append("")
        table.add_row(*row)
    out.print(table)

    comp = m.get("comparison") or {}
    if comp.get("flips"):
        f = comp["flips"]
        out.print(
            f"flipped vs baseline: [red]{f['to_wrong']} correct→wrong[/red] · "
            f"[green]{f['to_right']} wrong→correct[/green] · {f['changed']} other"
        )
    if comp.get("error"):
        out.print(f"[yellow]baseline: {comp['error']}[/yellow]")
    for g in report.gates:
        mark = "[green]PASS[/green]" if g.passed else "[red]FAIL[/red]"
        out.print(f"gate {mark} {g.name}: {g.message}")
    if report.skipped:
        out.print(f"[dim]resumed: {report.skipped} call(s) reused from checkpoint[/dim]")
    if report.run_dir.exists("dashboard.html"):
        out.print(f"dashboard: {report.run_dir.file('dashboard.html')}")
    out.print(f"metrics:   {report.run_dir.file('metrics.json')}")
    if report.run_dir.exists("labelled.jsonl"):
        out.print(f"labelled:  {report.run_dir.file('labelled.jsonl')}")
    if report.interrupted:
        out.print(f"[yellow]interrupted - resume with: --resume {report.run_dir.id}[/yellow]")
    if report.fatal_error:
        out.print(f"[red]run failed: {report.fatal_error}[/red]")


def resolve_run_or_exit(store: RunStore, ref: str):  # noqa: ANN201
    try:
        return store.resolve(ref)
    except RunNotFoundError as exc:
        console.print(f"[red]error:[/red] {exc}")
        raise typer.Exit(EXIT_CONFIG) from None
