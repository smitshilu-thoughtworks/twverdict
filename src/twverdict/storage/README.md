# `storage/`: files on disk

| File | Contents |
|---|---|
| `runs.py` | `RunStore` (`<storage>/runs/`): new run ids (`<utc>-<suite>-<hash6>`), `resolve()` for an id, unique prefix, `latest` or a path, and `list()`. `RunDir`: atomic JSON/JSONL/text writes (write to tmp, then rename) and manifest updates. The docstring lists the run directory layout. |
| `cache.py` | `ResponseCache`: SQLite (WAL) at `<storage>/cache.sqlite`, thread-safe, shared across runs. `cache_key()` hashes the canonical JSON of the key parts. Disabled with `--no-cache`. |
| `checkpoint.py` | `Checkpoint`: append-and-flush JSONL writer and loader. A torn last line from a hard kill is ignored. Used for `results.jsonl` and `raw/responses.jsonl`. |
| `datasets.py` | `load_records()`: JSONL/JSON/CSV loading, id/input/label/prediction field extraction, duplicate-id and missing-field errors. `data.from_run` resolves to a judge run's `labelled.jsonl`, with `latest` meaning the latest run that has a gold set. |

## Sharing storage

`storage.path` can point at a shared directory (a network drive or synced folder), so a team or
CI shares runs, baselines and the response cache. Run ids are timestamped and collision-checked.
