"""Azure OpenAI: deployment-scoped URL and ``api-version`` query parameter.

Auth is usually ``api_key_header`` with ``header: api-key`` or ``azure_ad``.
"""

from __future__ import annotations

from typing import Any

from twverdict.config.schema import EndpointConfig
from twverdict.providers.adapters.base import BaseAdapter, ChatPrompt, Completion, RequestSpec
from twverdict.providers.adapters.openai import chat_messages, parse_chat_completion

DEFAULT_API_VERSION = "2024-10-21"


class AzureOpenAIAdapter(BaseAdapter):
    def build_request(
        self, endpoint: EndpointConfig, prompt: ChatPrompt, params: dict[str, Any]
    ) -> RequestSpec:
        deployment = endpoint.deployment or self.model.model
        version = endpoint.api_version or DEFAULT_API_VERSION
        base = endpoint.url.rstrip("/")
        url = f"{base}/openai/deployments/{deployment}/chat/completions?api-version={version}"
        body = {"messages": chat_messages(prompt), **params}
        return RequestSpec("POST", url, body)

    def parse_response(self, body: Any) -> Completion:
        return parse_chat_completion(body)
