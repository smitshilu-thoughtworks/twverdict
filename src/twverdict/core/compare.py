"""Compare two runs: metric deltas, flipped records, prompt diff and config diff.

Flipped records are the real signal when iterating on a prompt:
  to_wrong  - correct in the baseline, not correct now (regressions)
  to_right  - not correct in the baseline, correct now (fixes)
  changed   - predicted label changed where neither side is scored as correct
              (e.g. judge label mode, where there is no gold label)
Records are matched by record id.
"""

from __future__ import annotations

import difflib
from typing import Any

# headline key -> True if higher is better
HEADLINE_DIRECTION: dict[str, bool] = {
    "accuracy": True,
    "accuracy_excluding_failures": True,
    "coverage": True,
    "macro_f1": True,
    "weighted_f1": True,
    "mean_judge_agreement": True,
    "parse_failure_rate": False,
    "error_rate": False,
    "cost_total": False,
    "cost_spent": False,
    "tokens_total": False,
    "tokens_in": False,
    "tokens_out": False,
    "latency_p50": False,
    "latency_p90": False,
    "latency_p99": False,
}


def metric_deltas(current: dict[str, Any], baseline: dict[str, Any]) -> dict[str, dict[str, Any]]:
    cur, base = current.get("headline", {}), baseline.get("headline", {})
    out: dict[str, dict[str, Any]] = {}
    for key, higher_better in HEADLINE_DIRECTION.items():
        a, b = cur.get(key), base.get(key)
        if not isinstance(a, int | float) or not isinstance(b, int | float):
            continue
        delta = a - b
        if abs(delta) < 1e-12:
            direction = "same"
        else:
            direction = "better" if (delta > 0) == higher_better else "worse"
        out[key] = {"current": a, "baseline": b, "delta": delta, "direction": direction}
    return out


def flipped_records(
    current: list[dict[str, Any]], baseline: list[dict[str, Any]]
) -> dict[str, Any]:
    base_by_id = {r["id"]: r for r in baseline}
    cur_ids = {r["id"] for r in current}
    to_wrong, to_right, changed = [], [], []
    for rec in current:
        before = base_by_id.get(rec["id"])
        if before is None:
            continue
        was, now = before["outcome"] == "correct", rec["outcome"] == "correct"
        entry = {
            "id": rec["id"],
            "input": rec.get("input", ""),
            "expected": rec.get("expected"),
            "expected_before": before.get("expected"),
            "before": before.get("predicted"),
            "after": rec.get("predicted"),
            "outcome_before": before["outcome"],
            "outcome_after": rec["outcome"],
            "reasoning_before": before.get("reasoning"),
            "reasoning_after": rec.get("reasoning"),
        }
        if was and not now:
            to_wrong.append(entry)
        elif now and not was:
            to_right.append(entry)
        elif not was and not now and (
            before.get("predicted") != rec.get("predicted")
            or before["outcome"] != rec["outcome"]
        ):
            changed.append(entry)
    return {
        "to_wrong": to_wrong,
        "to_right": to_right,
        "changed": changed,
        "matched": len(cur_ids & base_by_id.keys()),
        "only_in_current": len(cur_ids - base_by_id.keys()),
        "only_in_baseline": len(base_by_id.keys() - cur_ids),
    }


def line_diff(before: str, after: str) -> list[dict[str, str]]:
    """Full line diff as [{op: 'eq'|'add'|'del', text}] for rendering."""
    a, b = before.splitlines(), after.splitlines()
    out: list[dict[str, str]] = []
    for tag, i1, i2, j1, j2 in difflib.SequenceMatcher(None, a, b, autojunk=False).get_opcodes():
        if tag == "equal":
            out += [{"op": "eq", "text": t} for t in a[i1:i2]]
        else:
            out += [{"op": "del", "text": t} for t in a[i1:i2]]
            out += [{"op": "add", "text": t} for t in b[j1:j2]]
    return out


def _flatten(obj: Any, prefix: str = "") -> dict[str, Any]:
    if isinstance(obj, dict):
        flat: dict[str, Any] = {}
        for k, v in obj.items():
            flat.update(_flatten(v, f"{prefix}.{k}" if prefix else str(k)))
        return flat
    return {prefix: obj}


IGNORED_CONFIG_KEYS = {"baseline"}  # always differs between compared runs; not informative


def config_diff(before: dict[str, Any], after: dict[str, Any]) -> list[dict[str, Any]]:
    a, b = _flatten(before), _flatten(after)
    for key in IGNORED_CONFIG_KEYS:
        a.pop(key, None)
        b.pop(key, None)
    rows = []
    for key in sorted(a.keys() | b.keys()):
        if a.get(key) != b.get(key):
            rows.append({"key": key, "before": a.get(key), "after": b.get(key)})
    return rows


def compare_runs(current: dict[str, Any], baseline: dict[str, Any]) -> dict[str, Any]:
    """``current`` / ``baseline`` are run views as built by ``dashboard.model.load_run_view``."""
    return {
        "current_id": current["manifest"]["run_id"],
        "baseline_id": baseline["manifest"]["run_id"],
        "baseline_created_at": baseline["manifest"].get("created_at"),
        "metric_deltas": metric_deltas(current["metrics"], baseline["metrics"]),
        "flips": flipped_records(current["records"], baseline["records"]),
        "prompt_diff": line_diff(baseline.get("prompt", ""), current.get("prompt", "")),
        "prompt_changed": baseline.get("prompt", "") != current.get("prompt", ""),
        "config_diff": config_diff(baseline.get("config", {}), current.get("config", {})),
        "config_hash_changed": current["manifest"].get("config_hash")
        != baseline["manifest"].get("config_hash"),
    }
