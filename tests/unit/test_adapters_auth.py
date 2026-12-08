import json

import httpx

from twverdict.config.schema import (
    EndpointConfig,
    GenericAdapterConfig,
    GenericResponseConfig,
    ModelConfig,
    OAuth2ClientCredentialsAuth,
)
from twverdict.config.secrets import EnvResolver
from twverdict.providers.adapters import ChatPrompt, build_adapter
from twverdict.providers.auth import (
    AwsSigV4Auth,
    BearerTokenAuth,
    ClientCredentialsAuth,
    HeaderKeyAuth,
    QueryKeyAuth,
    StaticHeaderAuth,
    build_auth,
)

PROMPT = ChatPrompt(user="hello", system="be terse")


def model(provider, **kw):
    return ModelConfig(provider=provider, model=kw.pop("model", "x"),
                       endpoints=[{"url": "https://e.test"}], **kw)


def test_openai_adapter():
    a = build_adapter(model("openai"))
    spec = a.build_request(EndpointConfig(url="https://e.test/v1"), PROMPT, {"temperature": 0})
    assert spec.url == "https://e.test/v1/chat/completions"
    assert spec.json["messages"][0] == {"role": "system", "content": "be terse"}
    c = a.parse_response({"choices": [{"message": {"content": "ok"}}], "usage": {"prompt_tokens": 3, "completion_tokens": 1}})
    assert (c.text, c.tokens_in, c.tokens_out) == ("ok", 3, 1)


def test_anthropic_adapter():
    a = build_adapter(model("anthropic"))
    spec = a.build_request(EndpointConfig(url="https://api.anthropic.com"), PROMPT, {"seed": 1})
    assert spec.url == "https://api.anthropic.com/v1/messages"
    assert spec.json["system"] == "be terse" and "seed" not in spec.json
    assert spec.headers["anthropic-version"]
    c = a.parse_response({"content": [{"type": "text", "text": "hi"}], "usage": {"input_tokens": 4, "output_tokens": 2}})
    assert (c.text, c.tokens_in) == ("hi", 4)


def test_bedrock_adapter():
    a = build_adapter(model("bedrock", model="anthropic.claude-v1:0"))
    spec = a.build_request(EndpointConfig(url="https://bedrock-runtime.us-east-1.amazonaws.com"), PROMPT,
                           {"temperature": 0.2, "max_tokens": 50})
    assert spec.url.endswith("/model/anthropic.claude-v1%3A0/converse")
    assert spec.json["inferenceConfig"] == {"temperature": 0.2, "maxTokens": 50}
    c = a.parse_response({"output": {"message": {"content": [{"text": "x"}]}}, "usage": {"inputTokens": 1, "outputTokens": 1}})
    assert c.text == "x"


def test_azure_adapter():
    a = build_adapter(model("azure_openai", model="gpt"))
    spec = a.build_request(EndpointConfig(url="https://r.openai.azure.com", deployment="dep"), PROMPT, {})
    assert spec.url == "https://r.openai.azure.com/openai/deployments/dep/chat/completions?api-version=2024-10-21"
    assert "model" not in spec.json


def test_generic_adapter_templates_and_jsonpath():
    cfg = GenericAdapterConfig(
        request={"path": "/classify", "body": {"text": "{{ prompt }}", "opts": "{{ params }}", "t": "{{ params.temperature }}"}},
        response=GenericResponseConfig(text="$.result.label", tokens_in="$.usage.in"),
    )
    a = build_adapter(ModelConfig(provider="generic", endpoints=[{"url": "https://svc"}], generic=cfg))
    spec = a.build_request(EndpointConfig(url="https://svc"), PROMPT, {"temperature": 0.5})
    assert spec.url == "https://svc/classify"
    assert spec.json == {"text": "hello", "opts": {"temperature": 0.5}, "t": 0.5}
    c = a.parse_response({"result": {"label": "billing"}, "usage": {"in": 7}})
    assert (c.text, c.tokens_in) == ("billing", 7)


def _apply(auth: httpx.Auth) -> httpx.Request:
    seen = {}

    def handler(request):
        seen["r"] = request
        return httpx.Response(200)

    with httpx.Client(transport=httpx.MockTransport(handler)) as c:
        c.post("https://e.test/x", json={"a": 1}, auth=auth)
    return seen["r"]


def test_simple_auth_strategies():
    assert _apply(BearerTokenAuth("t")).headers["authorization"] == "Bearer t"
    assert _apply(HeaderKeyAuth("x-api-key", "k")).headers["x-api-key"] == "k"
    assert _apply(QueryKeyAuth("api_key", "k")).url.params["api_key"] == "k"
    assert _apply(StaticHeaderAuth({"X-A": "1"})).headers["x-a"] == "1"
    assert _apply(httpx.BasicAuth("u", "p")).headers["authorization"].startswith("Basic ")


def test_oauth_client_credentials_caches_and_refreshes_on_401():
    token_calls = {"n": 0}
    api_calls = []

    def handler(request):
        if request.url.path == "/token":
            token_calls["n"] += 1
            return httpx.Response(200, json={"access_token": f"tok{token_calls['n']}", "expires_in": 3600})
        api_calls.append(request.headers["authorization"])
        if request.headers["authorization"] == "Bearer tok1" and len(api_calls) > 1:
            return httpx.Response(401)  # token revoked
        return httpx.Response(200)

    transport = httpx.MockTransport(handler)
    token_client = httpx.Client(transport=transport)
    auth = ClientCredentialsAuth("https://idp.test/token", "id", "secret", "scope", token_client)
    with httpx.Client(transport=transport) as c:
        assert c.get("https://api.test/a", auth=auth).status_code == 200
        assert c.get("https://api.test/b", auth=auth).status_code == 200  # 401 -> refresh -> retry
    assert token_calls["n"] == 2
    assert api_calls == ["Bearer tok1", "Bearer tok1", "Bearer tok2"]


def test_build_auth_resolves_env_secret():
    cfg = OAuth2ClientCredentialsAuth(type="azure_ad", tenant_id="t", client_id="cid", client_secret="${TWV_TEST_KEY}")
    auth = build_auth(cfg, EnvResolver(), httpx.Client())
    assert isinstance(auth, ClientCredentialsAuth)
    assert auth._client_secret == "sk-test-SECRET-1234"
    assert cfg.resolved_token_url() == "https://login.microsoftonline.com/t/oauth2/v2.0/token"


def test_sigv4_signs_request():
    auth = AwsSigV4Auth("us-east-1", "bedrock", "AKIDEXAMPLE", "secret", None)
    r = _apply(auth)
    assert r.headers["authorization"].startswith("AWS4-HMAC-SHA256 Credential=AKIDEXAMPLE/")
    assert "x-amz-date" in r.headers
    assert json.loads(r.content) == {"a": 1}
