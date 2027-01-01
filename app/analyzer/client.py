"""Shared async OpenAI-compatible clients for the primary and fallback providers."""
from __future__ import annotations

from openai import AsyncOpenAI

from ..config import secrets, settings


def format_provider_error(exc: Exception) -> str:
    """Return a readable provider error without exposing request credentials."""
    status = getattr(exc, "status_code", None)
    detail = str(exc).strip()
    if status == 429:
        return f"HTTP 429 rate limit exceeded: {detail[:450]}"
    if status:
        return f"HTTP {status}: {detail[:470]}"
    return detail[:500] or exc.__class__.__name__


def background_analysis_mode() -> str:
    """Expose readiness without creating a provider client or returning credentials."""
    if not settings.ai.enabled:
        return "disabled"
    if not settings.ai.background_analysis:
        return "manual"
    if secrets.chatanywhere_api_key.strip() or (
        settings.ai.fallback_enabled and secrets.openrouter_api_key.strip()
    ):
        return "ready"
    return "missing_key"


def create_ai_client() -> AsyncOpenAI | None:
    if not settings.ai.enabled or not secrets.chatanywhere_api_key.strip():
        return None
    return AsyncOpenAI(
        api_key=secrets.chatanywhere_api_key.strip(),
        base_url=settings.ai.base_url,
    )


def create_fallback_client() -> AsyncOpenAI | None:
    """Create the configured OpenRouter client used after a primary failure."""
    if not settings.ai.enabled or not settings.ai.fallback_enabled or not secrets.openrouter_api_key.strip():
        return None
    return AsyncOpenAI(
        api_key=secrets.openrouter_api_key.strip(),
        base_url=settings.ai.fallback_base_url,
        default_headers={
            "HTTP-Referer": "http://127.0.0.1:8012",
            # HTTP header values must be ASCII; Chinese here causes
            # an encoding error before the request is sent.
            "X-Title": "News Search Radar",
        },
    )
