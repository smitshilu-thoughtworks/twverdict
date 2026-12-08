# `tests/unit/`

| File | Covers |
|---|---|
| `test_metrics.py` | Accuracy and per-label P/R/F1, macro/weighted averages, parse failures as their own outcome, fixed matrix shape, invalid gold and predictions, percentiles, cost (total vs spent). |
| `test_consensus.py` | unanimous, majority, fraction (including ties), failed judges counting against consensus. |
| `test_parsing.py` | auto/json/label/regex parse modes, fenced JSON, strictness (no guessing), case sensitivity. |
| `test_config.py` | Defaults, errors naming key and line, unknown keys, inline-secret rejection, missing env vars, CLI precedence, override error source, shorthands, YAML syntax errors, placeholder-preserving snapshots, config hash scope. |
| `test_secrets.py` | Env interpolation, missing secrets, a custom resolver backend, log scrubbing. |
| `test_retry_pool.py` | Backoff bounds and jitter, `Retry-After`, round-robin rotation, 429 cooldown, auth disable and fatal error. |
| `test_compare_gates_redact.py` | Flipped records, delta direction, line and config diffs, gates, redaction. |
| `test_adapters_auth.py` | Each adapter's request and response shapes, each auth strategy, OAuth token caching and refresh on 401, SigV4 signing. |
