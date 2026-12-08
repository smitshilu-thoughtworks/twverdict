"""The adapter interface every provider implements.

An adapter knows two things about a provider: how to turn a chat prompt plus
params into an HTTP request, and how to pull text and token counts out of the
response body. It knows nothing about auth, retries or concurrency.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Protocol

from twverdict.config.schema import EndpointConfig, ModelConfig


@dataclass(frozen=True)
class ChatPrompt:
    user: str
    system: str | None = None


@dataclass
class RequestSpec:
    method: str
    url: str
    json: Any
    headers: dict[str, str] = field(default_factory=dict)


@dataclass
class Completion:
    text: str
    tokens_in: int = 0
    tokens_out: int = 0
    raw: Any = None


class ResponseShapeError(ValueError):
    """The provider answered 2xx but the body did not have the expected shape."""


class Adapter(Protocol):
    def build_request(
        self, endpoint: EndpointConfig, prompt: ChatPrompt, params: dict[str, Any]
    ) -> RequestSpec: ...

    def parse_response(self, body: Any) -> Completion: ...


def join_url(base: str, suffix: str) -> str:
    """Append ``suffix`` unless the configured URL already ends with it."""
    base = base.rstrip("/")
    if base.endswith(suffix.rstrip("/")):
        return base
    return base + suffix


def as_int(value: Any) -> int:
    try:
        return int(value or 0)
    except (TypeError, ValueError):
        return 0


class BaseAdapter:
    def __init__(self, model: ModelConfig):
        self.model = model
