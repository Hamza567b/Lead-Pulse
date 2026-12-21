"""Provider interface plus helpers shared by every LLM backend."""
from __future__ import annotations

import json
import re
from abc import ABC, abstractmethod


class ConfigError(RuntimeError):
    """The app is not configured correctly (e.g. missing API key)."""


class LLMProvider(ABC):
    name: str = "base"

    def __init__(self, api_key: str, model: str) -> None:
        self.api_key = api_key
        self.model = model

    @abstractmethod
    async def complete(self, system: str, user: str) -> str:
        """Send one prompt and return the model's raw text (expected to be JSON)."""


def extract_json(text: str) -> dict:
    """Parse a JSON object from model output, tolerating ```json fences and stray prose."""
    cleaned = re.sub(r"^```(?:json)?\s*|\s*```$", "", text.strip(), flags=re.I)
    start, end = cleaned.find("{"), cleaned.rfind("}")
    if start == -1 or end <= start:
        raise ValueError("Response did not contain a JSON object")
    data = json.loads(cleaned[start : end + 1])
    if not isinstance(data, dict):
        raise ValueError("Response JSON was not an object")
    return data
