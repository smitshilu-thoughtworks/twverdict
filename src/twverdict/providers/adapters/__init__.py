"""Provider adapters behind one interface. See ``base.Adapter``."""

from __future__ import annotations

from twverdict.config.schema import ModelConfig
from twverdict.providers.adapters.anthropic import AnthropicAdapter
from twverdict.providers.adapters.azure_openai import AzureOpenAIAdapter
from twverdict.providers.adapters.base import (
    Adapter,
    ChatPrompt,
    Completion,
    RequestSpec,
    ResponseShapeError,
)
from twverdict.providers.adapters.bedrock import BedrockAdapter
from twverdict.providers.adapters.generic import GenericAdapter
from twverdict.providers.adapters.openai import OpenAIAdapter

ADAPTERS = {
    "openai": OpenAIAdapter,
    "anthropic": AnthropicAdapter,
    "bedrock": BedrockAdapter,
    "azure_openai": AzureOpenAIAdapter,
    "generic": GenericAdapter,
}


def build_adapter(model: ModelConfig) -> Adapter:
    return ADAPTERS[model.provider](model)


__all__ = [
    "ADAPTERS",
    "Adapter",
    "ChatPrompt",
    "Completion",
    "RequestSpec",
    "ResponseShapeError",
    "build_adapter",
]
