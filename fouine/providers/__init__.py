"""LLM providers.

Every provider implements one method:

    generate(system: str, prompt: str) -> str | None

returning the raw post text, or None if the model declined.

Pick one with LLM_PROVIDER:
    anthropic   Claude via the Anthropic SDK
    openai      any OpenAI-compatible endpoint: OpenAI, Ollama, LM Studio,
                OpenRouter, Groq, Together, vLLM, Gemini's OpenAI endpoint...
    command     pipe the prompt to any shell command and read stdout
    pkg.mod:Cls your own class, imported by path
"""

from __future__ import annotations

import importlib
import os
from typing import Protocol


class Provider(Protocol):
    def generate(self, system: str, prompt: str) -> str | None: ...


def _builtin(name: str):
    if name == "anthropic":
        from .anthropic_provider import AnthropicProvider
        return AnthropicProvider
    if name == "openai":
        from .openai_compat import OpenAICompatProvider
        return OpenAICompatProvider
    if name == "command":
        from .command import CommandProvider
        return CommandProvider
    return None


def get_provider(name: str | None = None) -> Provider:
    name = name or os.environ.get("LLM_PROVIDER", "anthropic")
    cls = _builtin(name)
    if cls is None:
        if ":" not in name:
            raise SystemExit(
                f"Unknown LLM_PROVIDER {name!r}. Use anthropic, openai, command, or module.path:ClassName"
            )
        module, attr = name.split(":", 1)
        cls = getattr(importlib.import_module(module), attr)
    return cls.from_env()
