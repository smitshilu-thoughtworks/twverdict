"""Metrics: classification quality, latency, tokens and cost.

Outcomes per record are one of:
  correct | incorrect | parse_failure | error | no_consensus

``parse_failure`` (the model answered but not with a valid label) and ``error``
(the call failed after all retries) are neither correct nor incorrect. They are
counted separately, shown as their own column in the confusion matrix, and
count as "not correct" in accuracy - the denominators are explicit in the output
so nobody has to guess which convention was used.
"""

from __future__ import annotations

import math
from collections.abc import Iterable
from typing import Any

PARSE_FAILURE = "__parse_failure__"
ERROR = "__error__"
NON_LABELS = (PARSE_FAILURE, ERROR)


def safe_div(a: float, b: float) -> float:
    return a / b if b else 0.0


def percentile(values: list[float], p: float) -> float | None:
    """Linear-interpolated percentile (same as numpy's default). p in [0, 100]."""
    if not values:
        return None
    s = sorted(values)
    k = (len(s) - 1) * p / 100
    lo, hi = math.floor(k), math.ceil(k)
    if lo == hi:
        return s[lo]
    return s[lo] + (s[hi] - s[lo]) * (k - lo)


def classification_metrics(
    pairs: Iterable[tuple[str, str]], labels: list[str]
) -> dict[str, Any]:
    """``pairs`` are (gold, predicted) where predicted may be PARSE_FAILURE or ERROR.

    Gold labels outside ``labels`` are counted in ``invalid_gold`` and excluded.
    """
    index = {lbl: i for i, lbl in enumerate(labels)}
    n = len(labels)
    matrix = [[0] * n for _ in range(n)]
    parse_fail_by_gold = [0] * n
    error_by_gold = [0] * n
    invalid_gold = 0
    invalid_pred_labels: dict[str, int] = {}

    for gold, pred in pairs:
        if gold not in index:
            invalid_gold += 1
            continue
        g = index[gold]
        if pred == PARSE_FAILURE:
            parse_fail_by_gold[g] += 1
        elif pred == ERROR:
            error_by_gold[g] += 1
        elif pred in index:
            matrix[g][index[pred]] += 1
        else:  # a prediction string that is not a label (score mode production data)
            parse_fail_by_gold[g] += 1
            invalid_pred_labels[pred] = invalid_pred_labels.get(pred, 0) + 1

    total = sum(map(sum, matrix)) + sum(parse_fail_by_gold) + sum(error_by_gold)
    correct = sum(matrix[i][i] for i in range(n))
    parse_failures = sum(parse_fail_by_gold)
    errors = sum(error_by_gold)
    labelled = total - parse_failures - errors

    per_label: dict[str, dict[str, float]] = {}
    for i, lbl in enumerate(labels):
        tp = matrix[i][i]
        predicted = sum(matrix[r][i] for r in range(n))
        support = sum(matrix[i]) + parse_fail_by_gold[i] + error_by_gold[i]
        precision = safe_div(tp, predicted)
        recall = safe_div(tp, support)
        f1 = safe_div(2 * precision * recall, precision + recall)
        per_label[lbl] = {
            "precision": precision,
            "recall": recall,
            "f1": f1,
            "support": support,
            "predicted": predicted,
        }

    present = [lbl for lbl in labels if per_label[lbl]["support"] > 0]
    supports = sum(per_label[lbl]["support"] for lbl in labels)

    def macro(key: str) -> float:
        return safe_div(sum(per_label[lbl][key] for lbl in present), len(present))

    def weighted(key: str) -> float:
        return safe_div(sum(per_label[lbl][key] * per_label[lbl]["support"] for lbl in labels), supports)

    return {
        "total": total,
        "correct": correct,
        "incorrect": labelled - correct,
        "parse_failures": parse_failures,
        "errors": errors,
        "invalid_gold": invalid_gold,
        "invalid_predictions": invalid_pred_labels,
        "accuracy": safe_div(correct, total),
        "accuracy_excluding_failures": safe_div(correct, labelled),
        "accuracy_denominator": "all scored records (parse failures and errors count as not correct)",
        "parse_failure_rate": safe_div(parse_failures, total),
        "error_rate": safe_div(errors, total),
        "macro_precision": macro("precision"),
        "macro_recall": macro("recall"),
        "macro_f1": macro("f1"),
        "weighted_precision": weighted("precision"),
        "weighted_recall": weighted("recall"),
        "weighted_f1": weighted("f1"),
        "per_label": per_label,
        "confusion_matrix": {
            "labels": labels,
            "rows": "actual",
            "columns": "predicted",
            "matrix": matrix,
            "parse_failures": parse_fail_by_gold,
            "errors": error_by_gold,
        },
    }


def usage_metrics(results: list[dict[str, Any]], prices: dict[str, dict[str, float]]) -> dict[str, Any]:
    """Tokens, cost and latency from per-call results.

    ``cost.total`` is what all calls in the run cost at list price; ``cost.spent``
    excludes cache hits (what this execution actually paid).
    """
    latencies = [r["latency_ms"] for r in results if r.get("latency_ms") is not None]
    tokens_in = sum(r.get("tokens_in", 0) for r in results)
    tokens_out = sum(r.get("tokens_out", 0) for r in results)
    by_model: dict[str, dict[str, Any]] = {}
    total_cost = spent_cost = 0.0
    for r in results:
        price = prices.get(r["model"], {})
        cost = (
            r.get("tokens_in", 0) * price.get("input_per_1m", 0.0)
            + r.get("tokens_out", 0) * price.get("output_per_1m", 0.0)
        ) / 1_000_000
        total_cost += cost
        if not r.get("cached"):
            spent_cost += cost
        m = by_model.setdefault(
            r["model"], {"calls": 0, "cached": 0, "tokens_in": 0, "tokens_out": 0, "cost": 0.0}
        )
        m["calls"] += 1
        m["cached"] += 1 if r.get("cached") else 0
        m["tokens_in"] += r.get("tokens_in", 0)
        m["tokens_out"] += r.get("tokens_out", 0)
        m["cost"] += cost
    cached = sum(1 for r in results if r.get("cached"))
    return {
        "calls": len(results),
        "cache_hits": cached,
        "cache_hit_rate": safe_div(cached, len(results)),
        "tokens_in": tokens_in,
        "tokens_out": tokens_out,
        "tokens_total": tokens_in + tokens_out,
        "cost": {"total": total_cost, "spent": spent_cost},
        "latency_ms": {
            "mean": safe_div(sum(latencies), len(latencies)) if latencies else None,
            "p50": percentile(latencies, 50),
            "p90": percentile(latencies, 90),
            "p99": percentile(latencies, 99),
            "max": max(latencies) if latencies else None,
        },
        "by_model": by_model,
    }
