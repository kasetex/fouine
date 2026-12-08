from __future__ import annotations

import logging
import os

import anthropic

log = logging.getLogger(__name__)


class AnthropicProvider:
    """Claude. Env: ANTHROPIC_API_KEY, LLM_MODEL (default claude-opus-5-5), LLM_EFFORT."""

    def __init__(self, model: str, effort: str = "medium"):
        self.model = model
        self.effort = effort
        self.client = anthropic.Anthropic()

    @classmethod
    def from_env(cls) -> "AnthropicProvider":
        return cls(
            model=os.environ.get("LLM_MODEL", "claude-opus-5-5"),
            effort=os.environ.get("LLM_EFFORT", "medium"),
        )

    def generate(self, system: str, prompt: str) -> str | None:
        response = self.client.beta.messages.create(
            model=self.model,
            max_tokens=4000,
            system=system,
            output_config={"effort": self.effort},
            betas=["server-side-fallback-2026-07-01"],
            fallbacks="default",
            messages=[{"role": "user", "content": prompt}],
        )
        if response.stop_reason == "refusal":
            log.warning("Claude declined this request.")
            return None
        return "".join(b.text for b in response.content if b.type == "text")
