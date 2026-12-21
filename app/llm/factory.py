"""Pick the provider from LLM_PROVIDER."""
from __future__ import annotations

from ..config import Settings
from .base import ConfigError, LLMProvider


def get_provider(settings: Settings) -> LLMProvider:
    if not settings.api_key:
        raise ConfigError(
            f"No API key for provider '{settings.llm_provider}'. "
            f"Set {settings.api_key_env_name} in your .env file and restart."
        )
    if settings.llm_provider == "openai":
        from .openai_provider import OpenAIProvider
        return OpenAIProvider(settings.api_key, settings.model_name)
    if settings.llm_provider == "gemini":
        from .gemini_provider import GeminiProvider
        return GeminiProvider(settings.api_key, settings.model_name)
    from .claude_provider import ClaudeProvider
    return ClaudeProvider(settings.api_key, settings.model_name)
