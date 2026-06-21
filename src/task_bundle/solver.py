from __future__ import annotations

from abc import ABC, abstractmethod
from pathlib import Path


class Solver(ABC):
    @abstractmethod
    def solve(self, description: str, repo_context: str) -> tuple[str, dict | None]:
        """Returns (patch_diff, usage_metadata)"""


class StubSolver(Solver):
    def __init__(self, patch_path: Path):
        self.patch_path = patch_path

    def solve(self, description: str, repo_context: str) -> tuple[str, dict | None]:
        return self.patch_path.read_text(encoding="utf-8"), None


class PatchSolver(Solver):
    def __init__(self, patch_content: str):
        self.patch_content = patch_content

    def solve(self, description: str, repo_context: str) -> tuple[str, dict | None]:
        return self.patch_content, None


class AnthropicSolver(Solver):
    def __init__(self, model: str = "claude-sonnet-4-6", max_tokens: int = 16000):
        import anthropic
        self.client = anthropic.Anthropic()
        self.model = model
        self.max_tokens = max_tokens

    def solve(self, description: str, repo_context: str) -> tuple[str, dict | None]:
        import re

        system = (
            "You are an expert software engineer. Produce a minimal unified diff "
            "that fixes the described issue. Output ONLY a valid unified diff. "
            "Do not modify test files."
        )

        response = self.client.messages.create(
            model=self.model,
            max_tokens=self.max_tokens,
            system=system,
            messages=[{"role": "user", "content": f"{description}\n\n{repo_context}"}],
        )

        text = next((b.text for b in response.content if b.type == "text"), "")
        usage = {
            "input_tokens": response.usage.input_tokens,
            "output_tokens": response.usage.output_tokens,
            "model": response.model,
        }

        fenced = re.search(r"```(?:diff)?\s*\n(.*?)```", text, re.DOTALL)
        patch = fenced.group(1).strip() if fenced else text.strip()

        return patch, usage


def get_solver(name: str, bundle_path: Path, **kwargs) -> Solver:
    if name == "stub":
        return StubSolver(bundle_path / "patch.diff")
    if name == "patch":
        patch_file = kwargs.get("patch_file", "patch.diff")
        return StubSolver(bundle_path / patch_file)
    if name == "anthropic":
        return AnthropicSolver(
            model=kwargs.get("model", "claude-sonnet-4-6"),
            max_tokens=kwargs.get("max_tokens", 16000),
        )
    raise ValueError(f"Unknown solver: {name}. Options: stub, patch, anthropic")
