from __future__ import annotations

import os
import shlex
import subprocess


class CommandProvider:
    """Run any command: the system prompt + prompt go to stdin, the post comes from stdout.

    Env: LLM_COMMAND, e.g.
      "ollama run llama3.1"
      "llm -m gemini-2.5-flash"
      "./my_model.sh"
    """

    def __init__(self, command: str, timeout: int = 600):
        self.argv = shlex.split(command)
        self.timeout = timeout

    @classmethod
    def from_env(cls) -> "CommandProvider":
        command = os.environ.get("LLM_COMMAND")
        if not command:
            raise SystemExit("Set LLM_COMMAND for the command provider.")
        return cls(command)

    def generate(self, system: str, prompt: str) -> str | None:
        result = subprocess.run(
            self.argv,
            input=f"{system}\n\n{prompt}",
            capture_output=True,
            text=True,
            timeout=self.timeout,
            check=True,
        )
        return result.stdout
