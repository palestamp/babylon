"""The one place that talks to OpenAI: configuration, client, prompts."""

from .client import (
    AIUnavailable,
    ai_enabled,
    complete,
    embed,
    get_async_client,
    get_client,
)

__all__ = [
    "AIUnavailable",
    "ai_enabled",
    "complete",
    "embed",
    "get_async_client",
    "get_client",
]
