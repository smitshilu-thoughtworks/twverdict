"""Build dashboard data from stored run artifacts only - never from live objects.

That is the decoupling guarantee: ``twverdict render <run>`` can regenerate any
dashboard from ``metrics.json`` + ``records.jsonl`` + snapshots without calling
a model, and a change to the dashboard never requires re-running anything.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from ruamel.yaml import YAML

from twverdict import __version__
from twverdict.core.compare import compare_runs
from twverdict.storage.runs import RunDir, RunNotFoundError, RunStore


def load_run_view(run: RunDir) -> dict[str, Any]:
    config_text = run.read_text("config.yaml") if run.exists("config.yaml") else ""
    config = YAML(typ="safe").load(config_text) if config_text else {}
    return {
        "manifest": run.manifest,
        "metrics": run.read_json("metrics.json") if run.exists("metrics.json") else {},
        "records": run.read_jsonl("records.jsonl"),
        "prompt": run.read_text("prompt.txt") if run.exists("prompt.txt") else "",
        "config_text": config_text,
        "config": config or {},
    }


def _summary(view: dict[str, Any]) -> dict[str, Any]:
    return {"manifest": view["manifest"], "metrics": view["metrics"], "prompt": view["prompt"]}


def build_run_dashboard(run: RunDir, store: RunStore | None = None) -> dict[str, Any]:
    view = load_run_view(run)
    data: dict[str, Any] = {
        "kind": "run",
        "generated_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "twverdict_version": __version__,
        "run": view,
        "baseline": None,
        "comparison": None,
    }
    baseline_ref = view["manifest"].get("baseline")
    if baseline_ref and store is not None:
        try:
            base_dir = store.resolve(baseline_ref)
            if base_dir.path != run.path:
                base_view = load_run_view(base_dir)
                data["baseline"] = _summary(base_view)
                data["comparison"] = compare_runs(view, base_view)
        except (RunNotFoundError, FileNotFoundError) as exc:
            data["baseline_error"] = str(exc)
    return data


def build_compare_dashboard(current: RunDir, baseline: RunDir) -> dict[str, Any]:
    cur, base = load_run_view(current), load_run_view(baseline)
    return {
        "kind": "compare",
        "generated_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "twverdict_version": __version__,
        "run": cur,
        "baseline": _summary(base),
        "comparison": compare_runs(cur, base),
    }
