"""Factory for instantiating the configured LLM provider."""

from __future__ import annotations

from app.config import Settings
from app.llm.base import LLMError, LLMProvider
from app.llm.gemini import GeminiProvider


def get_llm_provider(settings: Settings) -> LLMProvider:
    """Return the active LLMProvider implementation.

    To add another provider (e.g. OpenAI or Anthropic), implement LLMProvider
    in app/llm/ and add one branch here.
    """
    provider = settings.llm_provider.lower()
    if provider == "gemini":
        return GeminiProvider(
            api_key=settings.gemini_api_key,
            fallback_models=settings.gemini_fallback_models,
        )
    raise LLMError(f"Unsupported LLM_PROVIDER: {settings.llm_provider!r}")
