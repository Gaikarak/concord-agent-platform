"""LLM adapters. The product works with NO model: an extractive answerer is the default. When a key is present an
LLM drafts the answer, and the verifier decides whether to trust it."""

from __future__ import annotations

import json
import os
import urllib.request
from typing import Protocol


class LLM(Protocol):
    name: str

    def complete(self, system: str, user: str) -> str: ...


class OpenAICompatLLM:
    """Any OpenAI-compatible chat endpoint (OpenRouter, Azure OpenAI gateway, vLLM, Ollama...)."""

    def __init__(self, base_url: str, api_key: str, model: str, timeout: float = 30):
        self.base, self.key, self.model, self.timeout = base_url.rstrip("/"), api_key, model, timeout
        self.name = f"openai-compat:{model}"

    def complete(self, system: str, user: str) -> str:
        body = {
            "model": self.model,
            "temperature": 0,
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
        }
        req = urllib.request.Request(
            f"{self.base}/chat/completions",
            data=json.dumps(body).encode(),
            method="POST",
            headers={"Content-Type": "application/json", "Authorization": f"Bearer {self.key}"},
        )
        with urllib.request.urlopen(req, timeout=self.timeout) as r:
            return json.load(r)["choices"][0]["message"]["content"]


def llm_from_env() -> LLM | None:
    key = os.environ.get("OPENROUTER_API_KEY") or os.environ.get("LLM_API_KEY")
    if not key:
        return None
    return OpenAICompatLLM(
        os.environ.get("LLM_BASE_URL", "https://openrouter.ai/api/v1"),
        key,
        os.environ.get("LLM_MODEL", "openai/gpt-4o-mini"),
    )
