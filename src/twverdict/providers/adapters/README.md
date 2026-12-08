# `providers/adapters/`: provider request/response shapes

Each adapter implements the `Adapter` protocol from `base.py`:

```python
build_request(endpoint: EndpointConfig, prompt: ChatPrompt, params: dict) -> RequestSpec
parse_response(body: Any) -> Completion          # text, tokens_in, tokens_out, raw
```

Adapters know nothing about auth, retries or concurrency. They raise `ResponseShapeError` when a 2xx body has an unexpected shape, and the caller treats that as retryable.

| File | Provider | Notes |
|---|---|---|
| `openai.py` | `openai` | Chat Completions. Works for any OpenAI-compatible server. |
| `anthropic.py` | `anthropic` | Messages API, `anthropic-version` header, default `max_tokens`, drops `seed`. |
| `bedrock.py` | `bedrock` | Converse API. Maps params to `inferenceConfig`, and the rest go to `additionalModelRequestFields`. |
| `azure_openai.py` | `azure_openai` | Deployment-scoped URL plus `api-version`. |
| `generic.py` | `generic` | Body template rendered with Jinja2 (single-expression strings keep their JSON type), response fields extracted with JSONPath. This is also how eval calls your own service. |
| `base.py` | | Protocol, dataclasses, `join_url`, which appends the API path unless the configured URL already ends with it. |
| `__init__.py` | | The `ADAPTERS` registry and `build_adapter()`. |

## Adding a provider

1. Create `myprovider.py` with a class extending `BaseAdapter`.
2. Register it in `ADAPTERS` in `__init__.py`.
3. Add the name to `ProviderName` in `config/schema.py`.
4. Add a build/parse test in `tests/unit/test_adapters_auth.py`.
