"""OpenAI backend (JSON mode)."""
from __future__ import annotations

from .base import LLMProvider


class OpenAIProvider(LLMProvider):
    name = "openai"

    def __init__(self, api_key: str, model: str) -> None:
        super().__init__(api_key, model)
        from openai import AsyncOpenAI  # imported lazily so unused SDKs cost nothing

        self._client = AsyncOpenAI(api_key=api_key, timeout=60, max_retries=2)

    async def complete(self, system: str, user: str) -> str:
        resp = await self._client.chat.completions.create(
            model=self.model,
            messages=[{"role": "system", "content": system}, {"role": "user", "content": user}],
            response_format={"type": "json_object"},
            temperature=0.4,
        )
        return resp.choices[0].message.content or ""
