# `config/templates/`: `twverdict init` scaffolding

These files are copied verbatim by `twverdict init <dir>`:

| Template | Written to | Purpose |
|---|---|---|
| `starter.yaml` | `twverdict.yaml` | A fully commented suite covering eval, judge, gates, redaction, storage and execution. It is the quickest way to learn the config. |
| `classify.j2` | `prompts/classify.j2` | Starter prompt asking for `{"reasoning", "label"}` JSON. |
| `sample.jsonl` | `data/sample.jsonl` | Four records, so the suite runs immediately. |

They ship inside the wheel (see `force-include` in `pyproject.toml`). Keep `starter.yaml` valid: it is loaded in the test suite through the normal schema.
