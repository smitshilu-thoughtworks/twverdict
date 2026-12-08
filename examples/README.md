# `examples/`

Runnable suites for every command, using a local mock LLM, so no API key is needed.

```bash
python examples/mock_server.py &        # OpenAI-compatible mock on 127.0.0.1:8765

twverdict eval        -c examples/eval.yaml
twverdict eval        -c examples/eval.yaml --set prompt.template_file=prompts/route_v2.j2 --baseline latest
twverdict judge label -c examples/judge-label.yaml
twverdict eval        -c examples/eval-from-gold.yaml
twverdict judge score -c examples/judge-score.yaml
twverdict runs        -c examples/eval.yaml
```

Runs land in `../.twverdict/` (the repo root), set by `storage.path` in each suite.

| File | What it shows |
|---|---|
| `eval.yaml` | Prompt iteration: gates (`min_accuracy`, `max_accuracy_drop`) and redaction of the `customer_email` field and email patterns. |
| `judge-label.yaml` | A 5-judge panel: variance sampling (3 temperatures) plus a stability check (temperature 0, distinct seeds), unanimous agreement, coverage gate. |
| `judge-score.yaml` | Scores the `predicted` column against a `fraction: 0.75` consensus. |
| `eval-from-gold.yaml` | `data.from_run: latest`: eval on the gold set of the latest `judge label` run. |
| `providers.yaml` | Reference (not runnable): every provider adapter and auth type, multi-key rotation, and the generic adapter for your own service. |
| `mock_server.py` | Standard-library mock LLM. Keyword rules, temperature noise, per-model blind spots, a "better prompt" that unlocks extra rules, and non-answers that become parse failures. |
| [data/](data/) | Sample dataset. |
| [prompts/](prompts/) | Prompt templates (v1 and an improved v2). |
