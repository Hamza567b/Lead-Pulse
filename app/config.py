"""Environment-driven configuration (reads .env automatically)."""
from __future__ import annotations

from functools import lru_cache
from typing import Literal

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

# Cheap, fast defaults. Override with LLM_MODEL.
DEFAULT_MODELS = {
    "openai": "gpt-4o-mini",
    "gemini": "gemini-2.0-flash",
    "claude": "claude-haiku-4-5",
}

KEY_ENV_NAMES = {
    "openai": "OPENAI_API_KEY",
    "gemini": "GEMINI_API_KEY",
    "claude": "ANTHROPIC_API_KEY",
}


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    # LLM
    llm_provider: Literal["openai", "gemini", "claude"] = "openai"
    llm_model: str = ""
    openai_api_key: str = ""
    gemini_api_key: str = ""
    anthropic_api_key: str = ""

    # Scraping / performance
    concurrency: int = Field(5, ge=1, le=20)
    request_timeout: float = Field(10.0, gt=0, le=60)
    max_chars_per_page: int = Field(6000, ge=500, le=30000)
    max_leads: int = Field(500, ge=1, le=10000)
    allow_private_urls: bool = False
    user_agent: str = "LeadPulseBot/0.1 (self-hosted lead research; respects HTTP blocks)"

    # How many finished jobs to keep in memory
    max_jobs_kept: int = Field(25, ge=1, le=500)

    @field_validator("llm_provider", mode="before")
    @classmethod
    def _lowercase_provider(cls, value: str) -> str:
        # Accept "Claude", " OPENAI " etc.
        return value.strip().lower() if isinstance(value, str) else value

    @property
    def model_name(self) -> str:
        return self.llm_model.strip() or DEFAULT_MODELS[self.llm_provider]

    @property
    def api_key(self) -> str:
        return {
            "openai": self.openai_api_key,
            "gemini": self.gemini_api_key,
            "claude": self.anthropic_api_key,
        }[self.llm_provider].strip()

    @property
    def api_key_env_name(self) -> str:
        return KEY_ENV_NAMES[self.llm_provider]


@lru_cache
def get_settings() -> Settings:
    return Settings()
