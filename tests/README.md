# `tests/`

```bash
pytest            # everything, ~1s, no network
pytest tests/unit
pytest tests/integration
```

**Nothing in the test suite touches a real API.** HTTP goes through `httpx.MockTransport`,
injected with `build_registry(transport=...)` / `RunOptions(transport=...)`.

| Path | Contents |
|---|---|
| `conftest.py` | `FakeLLM`: an OpenAI-compatible fake with a pluggable `decide(text, body)`, per-key scripted status codes (`script`, `always`), call counters and an `on_request` hook. `write_suite()` writes a small suite (6 records, 4 labels) into `tmp_path`. An autouse fixture sets fake env secrets. |
| [unit/](unit/) | Pure logic and component tests. |
| [integration/](integration/) | The full pipeline against the mock provider. |
