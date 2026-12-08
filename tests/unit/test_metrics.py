from twverdict.core.metrics import (
    ERROR,
    PARSE_FAILURE,
    classification_metrics,
    percentile,
    usage_metrics,
)

LABELS = ["a", "b", "c"]


def test_perfect_predictions():
    m = classification_metrics([("a", "a"), ("b", "b"), ("c", "c")], LABELS)
    assert m["accuracy"] == 1.0
    assert m["macro_f1"] == 1.0
    assert m["confusion_matrix"]["matrix"] == [[1, 0, 0], [0, 1, 0], [0, 0, 1]]


def test_per_label_precision_recall_f1():
    pairs = [("a", "a"), ("a", "b"), ("b", "b"), ("b", "b"), ("c", "a")]
    m = classification_metrics(pairs, LABELS)
    pa, pb, pc = (m["per_label"][x] for x in LABELS)
    assert pa["precision"] == 0.5 and pa["recall"] == 0.5
    assert pb["precision"] == 2 / 3 and pb["recall"] == 1.0
    assert pc["precision"] == 0.0 and pc["recall"] == 0.0 and pc["f1"] == 0.0
    assert m["accuracy"] == 3 / 5
    # macro averages over labels present in gold; weighted by support
    expected_macro = (0.5 + 0.8 + 0.0) / 3
    assert abs(m["macro_f1"] - expected_macro) < 1e-9
    expected_weighted = (0.5 * 2 + 0.8 * 2 + 0.0 * 1) / 5
    assert abs(m["weighted_f1"] - expected_weighted) < 1e-9


def test_parse_failures_are_their_own_outcome():
    m = classification_metrics([("a", "a"), ("a", PARSE_FAILURE), ("b", ERROR)], LABELS)
    assert m["correct"] == 1
    assert m["incorrect"] == 0  # a parse failure is NOT folded into incorrect
    assert m["parse_failures"] == 1 and m["errors"] == 1
    assert m["accuracy"] == 1 / 3
    assert m["accuracy_excluding_failures"] == 1.0
    cm = m["confusion_matrix"]
    assert cm["parse_failures"] == [1, 0, 0] and cm["errors"] == [0, 1, 0]
    assert sum(map(sum, cm["matrix"])) == 1  # no failure lands in a label cell
    assert m["per_label"]["a"]["recall"] == 0.5  # a parse failure is still a miss


def test_matrix_has_fixed_shape_including_zero_labels():
    m = classification_metrics([("a", "a")], LABELS)
    assert len(m["confusion_matrix"]["matrix"]) == 3
    assert all(len(r) == 3 for r in m["confusion_matrix"]["matrix"])
    assert m["per_label"]["c"]["support"] == 0


def test_invalid_gold_and_unknown_predictions():
    m = classification_metrics([("zzz", "a"), ("a", "garbage")], LABELS)
    assert m["invalid_gold"] == 1
    assert m["parse_failures"] == 1
    assert m["invalid_predictions"] == {"garbage": 1}


def test_percentile_linear_interpolation():
    values = [10, 20, 30, 40, 50]
    assert percentile(values, 50) == 30
    assert percentile(values, 90) == 46
    assert percentile([], 50) is None
    assert percentile([7], 99) == 7


def test_usage_cost_and_cache():
    results = [
        {"model": "m", "tokens_in": 1_000_000, "tokens_out": 0, "latency_ms": 100, "cached": False},
        {"model": "m", "tokens_in": 0, "tokens_out": 1_000_000, "latency_ms": 300, "cached": True},
    ]
    u = usage_metrics(results, {"m": {"input_per_1m": 1.0, "output_per_1m": 2.0}})
    assert u["cost"]["total"] == 3.0
    assert u["cost"]["spent"] == 1.0
    assert u["cache_hit_rate"] == 0.5
    assert u["latency_ms"]["p50"] == 200
