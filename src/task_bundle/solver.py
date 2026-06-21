from __future__ import annotations

import re
from abc import ABC, abstractmethod
from pathlib import Path

from task_bundle.config import OPENROUTER_API_KEY


class Solver(ABC):
    @abstractmethod
    def solve(self, description: str) -> tuple[str, dict | None]:
        """Returns (patch_diff, usage_metadata)"""


class StubSolver(Solver):
    def __init__(self, patch_path: Path):
        self.patch_path = patch_path

    def solve(self, description: str) -> tuple[str, dict | None]:
        return self.patch_path.read_text(encoding="utf-8"), None


class PatchSolver(Solver):
    def __init__(self, patch_content: str):
        self.patch_content = patch_content

    def solve(self, description: str) -> tuple[str, dict | None]:
        return self.patch_content, None


class OpenRouterSolver(Solver):
    def __init__(self, model: str = "deepseek/deepseek-v4-flash", max_tokens: int = 16000):
        import openai
        self.client = openai.OpenAI(
            base_url="https://openrouter.ai/api/v1",
            api_key=OPENROUTER_API_KEY,
        )
        self.model = model
        self.max_tokens = max_tokens

    def solve(self, description: str) -> tuple[str, dict | None]:
        response = self.client.chat.completions.create(
            model=self.model,
            max_tokens=self.max_tokens,
            messages=[
                {
                    "role": "system",
                    "content": (
                        "You are an expert software engineer. Produce a minimal unified diff "
                        "that fixes the described issue. Output ONLY a valid unified diff. "
                        "Do not modify test files."
                    ),
                },
                {"role": "user", "content": description},
            ],
        )

        text = response.choices[0].message.content or ""
        usage = {
            "prompt_tokens": response.usage.prompt_tokens,
            "completion_tokens": response.usage.completion_tokens,
            "model": response.model,
        } if response.usage else None

        fenced = re.search(r"```(?:diff)?\s*\n(.*?)```", text, re.DOTALL)
        patch = fenced.group(1).strip() if fenced else text.strip()

        return patch, usage


def get_solver(name: str, bundle_path: Path, **kwargs) -> Solver:
    if name == "stub":
        return StubSolver(bundle_path / "patch.diff")
    if name == "patch":
        patch_file = kwargs.get("patch_file", "patch.diff")
        return StubSolver(bundle_path / patch_file)
    if name == "openrouter":
        return OpenRouterSolver(
            model=kwargs.get("model", "deepseek/deepseek-v4-flash"),
            max_tokens=kwargs.get("max_tokens", 16000),
        )
    raise ValueError(f"Unknown solver: {name}. Options: stub, patch, openrouter")
