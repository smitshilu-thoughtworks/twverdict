# `tests/integration/`

End-to-end runs through `execution.pipeline.execute_run` (and the Typer CLI) with a
`FakeLLM` mock transport. Each test gets its own `tmp_path` storage.

| File | Covers |
|---|---|
| `test_eval_flow.py` | Eval end to end and every artifact written; cache hits on rerun (zero HTTP calls, zero spend) and `--no-cache`; parse-failure accounting; baseline flips, prompt diff and regression gate (exit 1); `baseline: latest`; dashboard regenerated identically from artifacts; redaction and **no secret anywhere on disk**; one shared client for two keys on one URL, with traffic split across keys; CLI exit codes. |
| `test_judge_flow.py` | judge label (coverage, `labelled.jsonl`, `no_consensus.jsonl`, outlier agreement, pairwise matrix); distinct params per repeat; `--agreement` override; judge score; invalid production predictions; eval on a judge run's gold set (`from_run`). |
| `test_resilience.py` | 429 failover to a second key, 401 disabling a key, all keys dead (exit 3), 5xx retries, exhausted retries becoming the `error` outcome, graceful stop then `--resume`, resume refusal after a config change. |
