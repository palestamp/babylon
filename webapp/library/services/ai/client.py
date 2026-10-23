import logging

from django.conf import settings
from openai import AsyncOpenAI, OpenAI, OpenAIError

logger = logging.getLogger(__name__)


class AIUnavailable(Exception):
    """AI features can't be used: no API key, or the provider call failed."""


def ai_enabled() -> bool:
    """Whether an API key is configured (the UI uses this to offer AI options)."""
    return bool(settings.OPENAI_API_KEY)


def _require_key() -> str:
    if not settings.OPENAI_API_KEY:
        raise AIUnavailable("OPENAI_API_KEY is not configured")
    return settings.OPENAI_API_KEY


def get_client() -> OpenAI:
    """A client configured from settings (key, base URL, timeout, retries)."""
    return OpenAI(
        api_key=_require_key(),
        base_url=settings.OPENAI_BASE_URL or None,
        timeout=settings.OPENAI_TIMEOUT,
        max_retries=settings.OPENAI_MAX_RETRIES,
    )


def get_async_client() -> AsyncOpenAI:
    """Same configuration for the Agents SDK, which needs an async client."""
    return AsyncOpenAI(
        api_key=_require_key(),
        base_url=settings.OPENAI_BASE_URL or None,
        timeout=settings.OPENAI_TIMEOUT,
        max_retries=settings.OPENAI_MAX_RETRIES,
    )


def embed(texts: list[str]) -> list[list[float]]:
    """Embed several texts in one request; vectors come back in input order."""
    client = get_client()
    try:
        response = client.embeddings.create(
            model=settings.AI_EMBEDDING_MODEL, input=texts
        )
    except OpenAIError as e:
        raise AIUnavailable(f"embedding request failed: {e}") from e
    vectors = [item.embedding for item in sorted(response.data, key=lambda d: d.index)]
    if len(vectors) != len(texts):
        raise AIUnavailable(
            f"expected {len(texts)} embeddings, got {len(vectors)}"
        )
    return vectors


def complete(system: str, user: str, *, max_tokens: int, temperature: float) -> str:
    """One chat completion. Instructions go in `system`, untrusted data in `user`."""
    client = get_client()
    try:
        response = client.chat.completions.create(
            model=settings.AI_CHAT_MODEL,
            messages=[
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ],
            max_tokens=max_tokens,
            temperature=temperature,
        )
    except OpenAIError as e:
        raise AIUnavailable(f"chat request failed: {e}") from e
    return response.choices[0].message.content or ""
