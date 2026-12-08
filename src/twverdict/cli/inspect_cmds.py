"""``twverdict compare``, ``twverdict render`` and ``twverdict runs``: no model calls."""

from __future__ import annotations

from pathlib import Path
from typing import Annotated

import typer
from rich.table import Table

from twverdict.cli.common import DEFAULT_CONFIG, out, resolve_run_or_exit, storage_root
from twverdict.core.compare import compare_runs
from twverdict.dashboard.model import load_run_view
from twverdict.dashboard.render import render_compare, render_run
from twverdict.storage.runs import RunStore

ConfigOpt = Annotated[Path, typer.Option("--config", "-c", help="Suite file (only used to find storage).")]
StorageOpt = Annotated[str | None, typer.Option("--storage", help="Storage root containing runs/.")]


def compare_cmd(
    baseline: Annotated[str, typer.Argument(help="Baseline run (id, prefix, 'latest' or path).")],
    current: Annotated[str, typer.Argument(help="Run to compare against the baseline.")],
    config: ConfigOpt = Path(DEFAULT_CONFIG),
    storage: StorageOpt = None,
    output: Annotated[Path | None, typer.Option("--out", "-o", help="HTML output path.")] = None,
) -> None:
    """Diff two runs (eval or judge): deltas, flipped records, prompt and config diff.

    Writes a self-contained compare dashboard.
    """
    store = RunStore(storage_root(config, storage))
    base_dir = resolve_run_or_exit(store, baseline)
    cur_dir = resolve_run_or_exit(store, current)
    result = compare_runs(load_run_view(cur_dir), load_run_view(base_dir))

    table = Table(title=f"{base_dir.id}  →  {cur_dir.id}", title_justify="left", show_edge=False)
    for col in ("metric", "baseline", "current", "delta"):
        table.add_column(col, justify="left" if col == "metric" else "right")
    for key, d in result["metric_deltas"].items():
        color = {"better": "green", "worse": "red"}.get(d["direction"], "dim")
        table.add_row(key, f"{d['baseline']:.4g}", f"{d['current']:.4g}", f"[{color}]{d['delta']:+.4g}[/{color}]")
    out.print(table)
    f = result["flips"]
    out.print(
        f"flips: [red]{len(f['to_wrong'])} correct→wrong[/red] · "
        f"[green]{len(f['to_right'])} wrong→correct[/green] · {len(f['changed'])} other · "
        f"prompt {'changed' if result['prompt_changed'] else 'unchanged'} · "
        f"{len(result['config_diff'])} config key(s) differ"
    )
    path = output or (store.root / "compare" / f"{base_dir.id}__vs__{cur_dir.id}.html")
    render_compare(cur_dir, base_dir, path)
    out.print(f"dashboard: {path}")


def render_cmd(
    run: Annotated[str, typer.Argument(help="Run id, prefix, 'latest' or path.")] = "latest",
    config: ConfigOpt = Path(DEFAULT_CONFIG),
    storage: StorageOpt = None,
) -> None:
    """Regenerate a run's dashboard.html from its stored artifacts (no model calls)."""
    store = RunStore(storage_root(config, storage))
    run_dir = resolve_run_or_exit(store, run)
    path = render_run(run_dir, store)
    out.print(f"dashboard: {path}")


def runs_cmd(
    config: ConfigOpt = Path(DEFAULT_CONFIG),
    storage: StorageOpt = None,
    limit: Annotated[int, typer.Option("--limit", "-n")] = 20,
) -> None:
    """List recent runs."""
    store = RunStore(storage_root(config, storage))
    runs = store.list()[-limit:]
    if not runs:
        out.print(f"no runs under {store.runs_dir}")
        return
    table = Table(show_edge=False)
    table.add_column("run id", no_wrap=True, overflow="fold", min_width=24)
    for col in ("command", "status", "records", "accuracy", "coverage", "gates"):
        table.add_column(col)
    for r in runs:
        man = r.manifest
        head = (r.read_json("metrics.json") if r.exists("metrics.json") else {}).get("headline", {})
        acc, cov = head.get("accuracy"), head.get("coverage")
        gates = man.get("gates_passed")
        table.add_row(
            r.id,
            f"{man.get('command')} {man.get('mode') or ''}".strip(),
            man.get("status", "?"),
            str(man.get("records", "")),
            f"{acc * 100:.1f}%" if isinstance(acc, int | float) else "",
            f"{cov * 100:.1f}%" if isinstance(cov, int | float) else "",
            "" if gates is None else ("pass" if gates else "[red]fail[/red]"),
        )
    out.print(table)
