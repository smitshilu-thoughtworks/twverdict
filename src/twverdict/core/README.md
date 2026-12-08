# `core/`: pure evaluation logic

No I/O and no network: everything here takes plain data and returns plain data, so it is
easy to unit test and safe to reuse (the dashboard and `compare` call it on stored runs).

| File | Contents |
|---|---|
| `metrics.py` | `classification_metrics()`: accuracy, per-label P/R/F1, macro and weighted averages, and the confusion matrix over the fixed label set, with separate *parse failure* and *error* columns (`PARSE_FAILURE` / `ERROR` sentinels). `usage_metrics()`: tokens, cost (total vs spent), latency p50/p90/p99. `percentile()`. |
| `consensus.py` | `compute_consensus()` for `unanimous`, `majority` and `{fraction: f}`. The denominator is always the full panel, so failed judges count against consensus. |
| `aggregate.py` | Turns per-call results into `records.jsonl` rows and the `metrics.json` payload, for eval (`aggregate_eval`) and judge label/score (`aggregate_judge`, including coverage, per-judge agreement with panel and with consensus, and pairwise agreement). |
| `compare.py` | `compare_runs()`: headline deltas with better/worse direction, flipped records matched by id (`to_wrong`, `to_right`, `changed`), prompt line diff, config diff. |
| `gates.py` | `evaluate_gates()`: absolute floors and ceilings plus regression-vs-baseline gates. |
| `redact.py` | `Redactor`: field and pattern redaction, also scrubbing redacted values wherever they are echoed. |

## Outcome vocabulary

`correct`, `incorrect`, `parse_failure`, `error`, `no_consensus`, `invalid_gold`, and `consensus`
(label mode). A parse failure is never `incorrect`, and accuracy counts it as "not correct". Both
conventions are explicit in `metrics.json` (`accuracy` vs `accuracy_excluding_failures`).
