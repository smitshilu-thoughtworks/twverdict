"""Anthropic Messages API. Auth is ``api_key_header`` with ``header: x-api-key``."""

from __future__ import annotations

from typing import Any

from twverdict.config.schema import EndpointConfig
from twverdict.providers.adapters.base import (
    BaseAdapter,
    ChatPrompt,
    Completion,
    RequestSpec,
    ResponseShapeError,
    as_int,
    join_url,
)

ANTHROPIC_VERSION = "2023-06-01"
DEFAULT_MAX_TOKENS = 1024
UNSUPPORTED_PARAMS = {"seed"}  # the Messages API has no seed parameter


class AnthropicAdapter(BaseAdapter):
    def build_request(
        self, endpoint: EndpointConfig, prompt: ChatPrompt, params: dict[str, Any]
    ) -> RequestSpec:
        clean = {k: v for k, v in params.items() if k not in UNSUPPORTED_PARAMS}
        body: dict[str, Any] = {
            "model": self.model.model,
            "max_tokens": clean.pop("max_tokens", DEFAULT_MAX_TOKENS),
            "messages": [{"role": "user", "content": prompt.user}],
            **clean,
        }
        if prompt.system:
            body["system"] = prompt.system
        return RequestSpec(
            "POST",
            join_url(endpoint.url, "/v1/messages"),
            body,
            headers={"anthropic-version": ANTHROPIC_VERSION},
        )

    def parse_response(self, body: Any) -> Completion:
        try:
            blocks = body["content"]
            text = "".join(b.get("text", "") for b in blocks if b.get("type") == "text")
        except (KeyError, TypeError, AttributeError) as exc:
            raise ResponseShapeError(f"unexpected messages body: {exc!r}") from exc
        usage = body.get("usage") or {}
        return Completion(
            text=text,
            tokens_in=as_int(usage.get("input_tokens")),
            tokens_out=as_int(usage.get("output_tokens")),
            raw=body,
        )
