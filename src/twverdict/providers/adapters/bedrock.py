"""AWS Bedrock Converse API. Use with ``auth: {type: sigv4, region: ...}``.

Endpoint URL is the runtime host, e.g. https://bedrock-runtime.us-east-1.amazonaws.com
"""

from __future__ import annotations

from typing import Any
from urllib.parse import quote

from twverdict.config.schema import EndpointConfig
from twverdict.providers.adapters.base import (
    BaseAdapter,
    ChatPrompt,
    Completion,
    RequestSpec,
    ResponseShapeError,
    as_int,
)

# Converse inferenceConfig uses camelCase names.
INFERENCE_KEYS = {
    "temperature": "temperature",
    "max_tokens": "maxTokens",
    "maxTokens": "maxTokens",
    "top_p": "topP",
    "topP": "topP",
    "stop": "stopSequences",
    "stopSequences": "stopSequences",
}


class BedrockAdapter(BaseAdapter):
    def build_request(
        self, endpoint: EndpointConfig, prompt: ChatPrompt, params: dict[str, Any]
    ) -> RequestSpec:
        inference = {INFERENCE_KEYS[k]: v for k, v in params.items() if k in INFERENCE_KEYS}
        extra = {k: v for k, v in params.items() if k not in INFERENCE_KEYS and k != "seed"}
        body: dict[str, Any] = {
            "messages": [{"role": "user", "content": [{"text": prompt.user}]}],
        }
        if prompt.system:
            body["system"] = [{"text": prompt.system}]
        if inference:
            body["inferenceConfig"] = inference
        if extra:
            body["additionalModelRequestFields"] = extra
        url = f"{endpoint.url.rstrip('/')}/model/{quote(self.model.model, safe='')}/converse"
        return RequestSpec("POST", url, body)

    def parse_response(self, body: Any) -> Completion:
        try:
            blocks = body["output"]["message"]["content"]
            text = "".join(b.get("text", "") for b in blocks)
        except (KeyError, TypeError, AttributeError) as exc:
            raise ResponseShapeError(f"unexpected converse body: {exc!r}") from exc
        usage = body.get("usage") or {}
        return Completion(
            text=text,
            tokens_in=as_int(usage.get("inputTokens")),
            tokens_out=as_int(usage.get("outputTokens")),
            raw=body,
        )
