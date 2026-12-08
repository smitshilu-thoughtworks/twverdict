from twverdict.config.schema import GatesConfig, RedactConfig
from twverdict.core.compare import config_diff, flipped_records, line_diff, metric_deltas
from twverdict.core.gates import evaluate_gates
from twverdict.core.redact import Redactor


def rec(rid, outcome, pred):
    return {"id": rid, "outcome": outcome, "predicted": pred, "expected": "a", "input": rid}


def test_flipped_records():
    base = [rec("1", "correct", "a"), rec("2", "incorrect", "b"), rec("3", "incorrect", "b"), rec("4", "correct", "a")]
    cur = [rec("1", "incorrect", "c"), rec("2", "correct", "a"), rec("3", "parse_failure", None), rec("5", "correct", "a")]
    f = flipped_records(cur, base)
    assert [e["id"] for e in f["to_wrong"]] == ["1"]
    assert [e["id"] for e in f["to_right"]] == ["2"]
    assert [e["id"] for e in f["changed"]] == ["3"]
    assert f["only_in_current"] == 1 and f["only_in_baseline"] == 1 and f["matched"] == 3


def test_metric_delta_direction():
    d = metric_deltas(
        {"headline": {"accuracy": 0.9, "cost_total": 2.0, "latency_p50": 100}},
        {"headline": {"accuracy": 0.8, "cost_total": 1.0, "latency_p50": 100}},
    )
    assert d["accuracy"]["direction"] == "better"
    assert d["cost_total"]["direction"] == "worse"  # lower is better for cost
    assert d["latency_p50"]["direction"] == "same"


def test_line_diff_and_config_diff():
    ops = line_diff("a\nb\nc", "a\nB\nc")
    assert [o["op"] for o in ops] == ["eq", "del", "add", "eq"]
    rows = config_diff({"x": {"y": 1}, "baseline": None}, {"x": {"y": 2}, "baseline": "r1"})
    assert rows == [{"key": "x.y", "before": 1, "after": 2}]


def test_gates():
    metrics = {"headline": {"accuracy": 0.80, "parse_failure_rate": 0.1}}
    baseline = {"headline": {"accuracy": 0.85}}
    gates = GatesConfig(min_accuracy=0.75, max_accuracy_drop=0.02, max_parse_failure_rate=0.05)
    results = {g.name: g.passed for g in evaluate_gates(gates, metrics, baseline)}
    assert results == {"min_accuracy": True, "max_accuracy_drop": False, "max_parse_failure_rate": False}
    no_base = evaluate_gates(GatesConfig(max_accuracy_drop=0.02), metrics, None)
    assert no_base[0].passed  # skipped without a baseline


def test_redactor_fields_patterns_and_echoes():
    r = Redactor(RedactConfig(fields=["email", "acct.number"], patterns=[r"\d{4}-\d{4}"]))
    out = r.record({"email": "jo@x.com", "acct": {"number": "12345678"}, "text": "card 1234-5678"})
    assert out["email"] == "[REDACTED]" and out["acct"]["number"] == "[REDACTED]"
    assert out["text"] == "card [REDACTED]"
    # the redacted field's value is also scrubbed if echoed elsewhere (e.g. model reasoning)
    assert r.text("customer jo@x.com wrote in") == "customer [REDACTED] wrote in"
