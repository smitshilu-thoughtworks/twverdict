"""CI gates: absolute thresholds and regressions against the baseline.

``twverdict eval`` / ``judge score`` exit with code 1 if any gate fails.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Any

from twverdict.config.schema import GatesConfig


@dataclass
class GateResult:
    name: str
    passed: bool
    actual: float | None
    threshold: float
    message: str

    def as_dict(self) -> dict[str, Any]:
        return asdict(self)


def _get(metrics: dict[str, Any], key: str) -> float | None:
    value = metrics.get("headline", {}).get(key)
    return float(value) if isinstance(value, int | float) else None


def evaluate_gates(
    gates: GatesConfig, metrics: dict[str, Any], baseline: dict[str, Any] | None
) -> list[GateResult]:
    results: list[GateResult] = []

    def floor(name: str, key: str, threshold: float | None) -> None:
        if threshold is None:
            return
        actual = _get(metrics, key)
        passed = actual is not None and actual >= threshold
        results.append(GateResult(name, passed, actual, threshold,
                                  f"{key} {_fmt(actual)} {'>=' if passed else '<'} {threshold:.4f}"))

    def ceiling(name: str, key: str, threshold: float | None) -> None:
        if threshold is None:
            return
        actual = _get(metrics, key)
        passed = actual is not None and actual <= threshold
        results.append(GateResult(name, passed, actual, threshold,
                                  f"{key} {_fmt(actual)} {'<=' if passed else '>'} {threshold:.4f}"))

    def drop(name: str, key: str, threshold: float | None) -> None:
        if threshold is None:
            return
        if baseline is None:
            results.append(GateResult(name, True, None, threshold,
                                      f"{key}: no baseline set, regression gate skipped"))
            return
        now, then = _get(metrics, key), _get(baseline, key)
        if now is None or then is None:
            results.append(GateResult(name, False, None, threshold, f"{key} missing in run or baseline"))
            return
        delta = now - then
        passed = delta >= -threshold - 1e-12
        results.append(GateResult(
            name, passed, delta, threshold,
            f"{key} changed {delta:+.4f} vs baseline (allowed drop {threshold:.4f})",
        ))

    floor("min_accuracy", "accuracy", gates.min_accuracy)
    floor("min_macro_f1", "macro_f1", gates.min_macro_f1)
    floor("min_coverage", "coverage", gates.min_coverage)
    ceiling("max_parse_failure_rate", "parse_failure_rate", gates.max_parse_failure_rate)
    drop("max_accuracy_drop", "accuracy", gates.max_accuracy_drop)
    drop("max_macro_f1_drop", "macro_f1", gates.max_macro_f1_drop)
    return results


def _fmt(v: float | None) -> str:
    return "n/a" if v is None else f"{v:.4f}"
