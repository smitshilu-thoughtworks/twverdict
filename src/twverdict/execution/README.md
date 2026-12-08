# `execution/`: running a suite

| File | Contents |
|---|---|
| `pipeline.py` | `execute_run(loaded, RunOptions)`: the whole run. Loads data, expands work items, creates or resumes the run dir, runs, aggregates, compares with the baseline, evaluates gates, writes artifacts, renders the dashboard. Defines the exit codes and `RunReport`. The CLI is a thin wrapper around this. |
| `tasks.py` | `JudgeSpec` (one model × repeat, with per-repeat temperature/seed) and `WorkItem` (one record × one judge, with its cache key). `expand_panel()` and `target_judge()`. |
| `target.py` | `PromptRenderer`: Jinja2 with `StrictUndefined`. Variables are `input`, `record`, `labels` and `labels_text`. This is the eval "target" abstraction: an LLM target, where a `generic` model turns it into a service target. |
| `caller.py` | `call_model()`: one call with retries, backoff and jitter, endpoint rotation and failover (429 → cooldown and next endpoint, 401/403 → disable, 5xx/transport → backoff). Raises `Interrupted` when the run is stopping. |
| `retry.py` | `RetryPolicy` (equal-jitter exponential backoff, honours `Retry-After`) and the retryable status set. |
| `runner.py` | `Runner`: `ThreadPoolExecutor`, per-model semaphores, cache lookups, response parsing, redaction, checkpointing from the main thread (single writer), graceful Ctrl-C (`request_stop()` does the same thing programmatically). |
| `parsing.py` | Response → label or parse failure (`auto`, `json`, `label` and `regex` modes). Deliberately conservative: a response is never guessed into a label. |

## Invariants

- One `httpx.Client` per endpoint origin, created only by `providers/registry.py`.
- Only the main thread writes `results.jsonl`, so each line is one complete result and resume is safe.
- An `Interrupted` call is not recorded, so resume re-runs it (or serves it from the cache).
- Repeats always get distinct cache keys (the repeat index is part of the key).
