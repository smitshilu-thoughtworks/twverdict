"""Turn per-call results into per-record rows and the metrics document.

Pure functions (no I/O): given records, call results and config, produce
``records.jsonl`` rows and the ``metrics.json`` payload. This is what makes the
dashboard reproducible from stored artifacts alone.
"""

from __future__ import annotations

from collections import Counter, defaultdict
from typing import Any

from twverdict.core.consensus import compute_consensus, describe_rule
from twverdict.core.metrics import (
    ERROR,
    PARSE_FAILURE,
    classification_metrics,
    safe_div,
    usage_metrics,
)
from twverdict.core.redact import Redactor
from twverdict.storage.datasets import Record

SCHEMA_VERSION = 1


def _verdict(result: dict[str, Any]) -> dict[str, Any]:
    return {
        "judge": result["judge_id"],
        "model": result["model"],
        "repeat": result.get("repeat", 0),
        "label": result.get("label"),
        "status": result["status"],
        "reasoning": result.get("reasoning"),
        "response_text": result.get("response_text"),
        "error": result.get("error"),
        "latency_ms": result.get("latency_ms"),
        "cached": result.get("cached", False),
    }


def _pred_token(result: dict[str, Any]) -> str:
    if result["status"] == "ok" and result.get("label") is not None:
        return result["label"]
    return ERROR if result["status"] == "error" else PARSE_FAILURE


def _outcome(expected: str | None, pred: str, labels: list[str]) -> str:
    if expected is None or expected not in labels:
        return "invalid_gold"
    if pred == PARSE_FAILURE:
        return "parse_failure"
    if pred == ERROR:
        return "error"
    if pred not in labels:
        return "parse_failure"
    return "correct" if pred == expected else "incorrect"


def _base_row(rec: Record, redactor: Redactor) -> dict[str, Any]:
    fields = redactor.record(rec.fields)
    return {"id": rec.id, "input": redactor.text(rec.input_text), "fields": fields}


def _headline_from(
    cls: dict[str, Any] | None, usage: dict[str, Any], n_records: int
) -> dict[str, Any]:
    h: dict[str, Any] = {"records": n_records}
    if cls:
        h.update(
            accuracy=cls["accuracy"],
            accuracy_excluding_failures=cls["accuracy_excluding_failures"],
            macro_f1=cls["macro_f1"],
            weighted_f1=cls["weighted_f1"],
            parse_failure_rate=cls["parse_failure_rate"],
            error_rate=cls["error_rate"],
        )
    lat = usage["latency_ms"]
    h.update(
        cost_total=usage["cost"]["total"],
        cost_spent=usage["cost"]["spent"],
        tokens_in=usage["tokens_in"],
        tokens_out=usage["tokens_out"],
        tokens_total=usage["tokens_total"],
        latency_p50=lat["p50"],
        latency_p90=lat["p90"],
        latency_p99=lat["p99"],
        calls=usage["calls"],
        cache_hit_rate=usage["cache_hit_rate"],
    )
    return h


# --------------------------------------------------------------------- eval


def aggregate_eval(
    records: list[Record],
    results: list[dict[str, Any]],
    labels: list[str],
    prices: dict[str, dict[str, float]],
    redactor: Redactor,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    by_record = {r["record_id"]: r for r in results}
    rows: list[dict[str, Any]] = []
    pairs: list[tuple[str, str]] = []
    pending = 0
    for rec in records:
        result = by_record.get(rec.id)
        if result is None:
            pending += 1
            continue
        pred = _pred_token(result)
        outcome = _outcome(rec.gold, pred, labels)
        if outcome != "invalid_gold":
            pairs.append((rec.gold or "", pred))
        rows.append({
            **_base_row(rec, redactor),
            "expected": rec.gold,
            "predicted": result.get("label"),
            "outcome": outcome,
            "reasoning": result.get("reasoning"),
            "response_text": result.get("response_text"),
            "error": result.get("error"),
            "verdicts": [_verdict(result)],
        })
    cls = classification_metrics(pairs, labels)
    usage = usage_metrics(results, prices)
    headline = _headline_from(cls, usage, len(rows))
    metrics = {
        "schema_version": SCHEMA_VERSION,
        "headline": headline,
        "classification": cls,
        "outcomes": dict(Counter(r["outcome"] for r in rows)),
        "pending_records": pending,
        "usage": usage,
    }
    return rows, metrics


# -------------------------------------------------------------------- judge


def _judge_stats(
    judge_ids: list[str],
    verdicts_by_record: dict[str, dict[str, dict[str, Any]]],
    consensus_by_record: dict[str, str | None],
    plurality_by_record: dict[str, str | None],
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Per-judge agreement.

    ``agreement_with_consensus`` only looks at records that reached consensus (under a
    unanimous rule it is 100% by definition). ``agreement_with_panel`` compares each
    judge with the panel's plurality label on every record, so an outlier is visible
    whatever the agreement rule.
    """
    stats = []
    for j in judge_ids:
        agree = covered = parse_fail = errors = 0
        panel_agree = panel_total = 0
        dist: Counter[str] = Counter()
        for rid, verdicts in verdicts_by_record.items():
            v = verdicts.get(j)
            if v is None:
                continue
            if v["status"] == "parse_failure":
                parse_fail += 1
            elif v["status"] == "error":
                errors += 1
            elif v["label"]:
                dist[v["label"]] += 1
            consensus = consensus_by_record.get(rid)
            if consensus is not None:
                covered += 1
                agree += 1 if v["label"] == consensus else 0
            plurality = plurality_by_record.get(rid)
            if plurality is not None:
                panel_total += 1
                panel_agree += 1 if v["label"] == plurality else 0
        total = sum(1 for vs in verdicts_by_record.values() if j in vs)
        stats.append({
            "judge": j,
            "agreement_with_consensus": safe_div(agree, covered),
            "agreed": agree,
            "covered_records": covered,
            "agreement_with_panel": safe_div(panel_agree, panel_total),
            "panel_agreed": panel_agree,
            "panel_records": panel_total,
            "parse_failures": parse_fail,
            "errors": errors,
            "calls": total,
            "label_distribution": dict(dist),
        })

    # Pairwise agreement over records where both judges produced a label.
    pairwise: dict[str, dict[str, float | None]] = {}
    for a in judge_ids:
        pairwise[a] = {}
        for b in judge_ids:
            both = same = 0
            for verdicts in verdicts_by_record.values():
                va, vb = verdicts.get(a), verdicts.get(b)
                if va and vb and va["label"] and vb["label"]:
                    both += 1
                    same += 1 if va["label"] == vb["label"] else 0
            pairwise[a][b] = safe_div(same, both) if both else None
    return stats, {"judges": judge_ids, "matrix": pairwise}


def aggregate_judge(
    mode: str,
    records: list[Record],
    results: list[dict[str, Any]],
    judge_ids: list[str],
    labels: list[str],
    agreement: Any,
    prices: dict[str, dict[str, float]],
    redactor: Redactor,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    assert mode in ("label", "score")
    grouped: dict[str, dict[str, dict[str, Any]]] = defaultdict(dict)
    for r in results:
        grouped[r["record_id"]][r["judge_id"]] = r

    rows: list[dict[str, Any]] = []
    verdicts_by_record: dict[str, dict[str, dict[str, Any]]] = {}
    consensus_by_record: dict[str, str | None] = {}
    plurality_by_record: dict[str, str | None] = {}
    pairs: list[tuple[str, str]] = []
    pending = 0

    for rec in records:
        judged = grouped.get(rec.id, {})
        if len(judged) < len(judge_ids):
            pending += 1
            continue
        ordered = [judged[j] for j in judge_ids]
        verdicts = [_verdict(r) for r in ordered]
        verdicts_by_record[rec.id] = {v["judge"]: v for v in verdicts}
        cons = compute_consensus([v["label"] if v["status"] == "ok" else None for v in verdicts], agreement)
        consensus_by_record[rec.id] = cons.label
        ranked = sorted(cons.votes.items(), key=lambda kv: -kv[1])
        tied = len(ranked) > 1 and ranked[0][1] == ranked[1][1]
        plurality_by_record[rec.id] = ranked[0][0] if ranked and not tied else None

        row = {
            **_base_row(rec, redactor),
            "consensus": cons.label,
            "consensus_reached": cons.reached,
            "support": cons.support,
            "votes": cons.votes,
            "verdicts": verdicts,
            "reasoning": None,
            "error": None,
        }
        if mode == "label":
            row.update(
                expected=None,
                predicted=cons.label,
                outcome="consensus" if cons.reached else "no_consensus",
            )
        else:
            pred = rec.prediction
            if not cons.reached:
                outcome = "no_consensus"
            else:
                token = pred if pred is not None else PARSE_FAILURE
                outcome = _outcome(cons.label, token, labels)
                pairs.append((cons.label or "", token))
            row.update(
                expected=cons.label,
                predicted=pred,
                outcome=outcome,
                error="production prediction missing" if pred is None and cons.reached else None,
            )
        rows.append(row)

    n = len(rows)
    covered = sum(1 for r in rows if r["consensus_reached"])
    judge_stats, pairwise = _judge_stats(
        judge_ids, verdicts_by_record, consensus_by_record, plurality_by_record
    )
    usage = usage_metrics(results, prices)
    call_failures = sum(1 for r in results if r["status"] == "parse_failure")
    call_errors = sum(1 for r in results if r["status"] == "error")

    cls = classification_metrics(pairs, labels) if mode == "score" else None
    headline = _headline_from(cls, usage, n)
    headline["coverage"] = safe_div(covered, n)
    headline["consensus_records"] = covered
    headline["no_consensus_records"] = n - covered
    headline["mean_judge_agreement"] = safe_div(
        sum(s["agreement_with_panel"] for s in judge_stats), len(judge_stats)
    )
    headline["judge_parse_failure_rate"] = safe_div(call_failures, len(results))
    headline["judge_error_rate"] = safe_div(call_errors, len(results))
    if mode == "label":
        headline["parse_failure_rate"] = headline["judge_parse_failure_rate"]
        headline["error_rate"] = headline["judge_error_rate"]

    consensus_dist = Counter(r["consensus"] for r in rows if r["consensus_reached"])
    metrics = {
        "schema_version": SCHEMA_VERSION,
        "headline": headline,
        "classification": cls,
        "consensus": {
            "rule": describe_rule(agreement),
            "panel_size": len(judge_ids),
            "coverage": headline["coverage"],
            "covered": covered,
            "not_covered": n - covered,
            "label_distribution": {lbl: consensus_dist.get(lbl, 0) for lbl in labels},
        },
        "judges": judge_stats,
        "judge_pairwise_agreement": pairwise,
        "outcomes": dict(Counter(r["outcome"] for r in rows)),
        "pending_records": pending,
        "usage": usage,
    }
    return rows, metrics
