from __future__ import annotations

import os


class OpenAICompatProvider:
    """Any server that speaks the OpenAI chat-completions API.

    Env:
      LLM_MODEL     model name, e.g. gpt-5, llama3.1, google/gemini-2.5-pro
      LLM_BASE_URL  e.g. http://localhost:11434/v1 (Ollama),
                    http://localhost:1234/v1 (LM Studio),
                    https://openrouter.ai/api/v1
                    (omit for api.openai.com)
      LLM_API_KEY   key for that server (local servers accept any string)
      LLM_TEMPERATURE  optional
      LLM_EFFORT    optional reasoning_effort (e.g. low/high for DeepSeek, OpenAI o-series/gpt-5)
    """

    def __init__(self, model: str, base_url: str | None, api_key: str | None,
                 temperature: float | None, effort: str | None = None):
        from openai import OpenAI  # optional dependency

        self.model = model
        self.temperature = temperature
        self.effort = effort
        self.client = OpenAI(base_url=base_url, api_key=api_key or "not-needed")

    @classmethod
    def from_env(cls) -> "OpenAICompatProvider":
        model = os.environ.get("LLM_MODEL")
        if not model:
            raise SystemExit("Set LLM_MODEL for the openai provider.")
        temp = os.environ.get("LLM_TEMPERATURE")
        return cls(
            model=model,
            base_url=os.environ.get("LLM_BASE_URL") or None,
            api_key=os.environ.get("LLM_API_KEY") or os.environ.get("OPENAI_API_KEY"),
            temperature=float(temp) if temp else None,
            effort=os.environ.get("LLM_EFFORT") or None,
        )

    def generate(self, system: str, prompt: str) -> str | None:
        kwargs = {}
        if self.temperature is not None:
            kwargs["temperature"] = self.temperature
        if self.effort:
            kwargs["reasoning_effort"] = self.effort
        resp = self.client.chat.completions.create(
            model=self.model,
            messages=[
                {"role": "system", "content": system},
                {"role": "user", "content": prompt},
            ],
            **kwargs,
        )
        msg = resp.choices[0].message
        if getattr(msg, "refusal", None):
            return None
        return msg.content
