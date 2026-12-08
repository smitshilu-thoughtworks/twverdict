"""OpenAI-compatible chat completions (OpenAI, vLLM, Ollama, LM Studio, LiteLLM...)."""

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


def chat_messages(prompt: ChatPrompt) -> list[dict[str, str]]:
    messages = []
    if prompt.system:
        messages.append({"role": "system", "content": prompt.system})
    messages.append({"role": "user", "content": prompt.user})
    return messages


def parse_chat_completion(body: Any) -> Completion:
    try:
        text = body["choices"][0]["message"]["content"] or ""
    except (KeyError, IndexError, TypeError) as exc:
        raise ResponseShapeError(f"unexpected chat completion body: {exc!r}") from exc
    usage = body.get("usage") or {}
    return Completion(
        text=text,
        tokens_in=as_int(usage.get("prompt_tokens")),
        tokens_out=as_int(usage.get("completion_tokens")),
        raw=body,
    )


class OpenAIAdapter(BaseAdapter):
    def build_request(
        self, endpoint: EndpointConfig, prompt: ChatPrompt, params: dict[str, Any]
    ) -> RequestSpec:
        body = {"model": self.model.model, "messages": chat_messages(prompt), **params}
        return RequestSpec("POST", join_url(endpoint.url, "/chat/completions"), body)

    def parse_response(self, body: Any) -> Completion:
        return parse_chat_completion(body)
