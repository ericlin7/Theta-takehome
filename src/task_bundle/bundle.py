from __future__ import annotations

import json
from pathlib import Path
from typing import Optional

from pydantic import ValidationError

from task_bundle.models import TaskMetadata


class BundleError(Exception):
    pass


class Bundle:
    def __init__(self, path: Path):
        self.path = path.resolve()
        self.task_json_path = self.path / "task.json"
        self.description_path = self.path / "description.md"
        self.patch_path = self.path / "patch.diff"
        self.testpatch_path = self.path / "testpatch.diff"
        self.fail2pass_path = self.path / "tests" / "fail2pass"
        self.pass2pass_path = self.path / "tests" / "pass2pass"
        self.run_script_path = self.path / "run_script.sh"
        self.parser_path = self.path / "parser.py"
        self.results_dir = self.path / "results"
        self._metadata: Optional[TaskMetadata] = None

    @property
    def metadata(self) -> TaskMetadata:
        if self._metadata is None:
            self._metadata = self._load_metadata()
        return self._metadata

    def _load_metadata(self) -> TaskMetadata:
        if not self.task_json_path.exists():
            raise BundleError(f"task.json not found at {self.task_json_path}")
        try:
            data = json.loads(self.task_json_path.read_text(encoding="utf-8"))
            return TaskMetadata(**data)
        except (json.JSONDecodeError, ValidationError) as e:
            raise BundleError(f"Invalid task.json: {e}")

    def validate_structure(self) -> list[str]:
        errors = []
        if not self.task_json_path.exists():
            errors.append("Missing task.json")
        else:
            try:
                self._load_metadata()
            except BundleError as e:
                errors.append(str(e))
        if not self.description_path.exists():
            errors.append("Missing description.md")
        if not self.testpatch_path.exists():
            errors.append("Missing testpatch.diff")
        if not self.fail2pass_path.exists():
            errors.append("Missing tests/fail2pass")
        if not self.pass2pass_path.exists():
            errors.append("Missing tests/pass2pass")
        return errors

    def get_description(self) -> str:
        return self.description_path.read_text(encoding="utf-8")

    def get_patch(self) -> str:
        return self.patch_path.read_text(encoding="utf-8")

    def get_testpatch(self) -> str:
        return self.testpatch_path.read_text(encoding="utf-8")

    def get_test_names(self, category: str) -> list[str]:
        path = self.fail2pass_path if category == "fail2pass" else self.pass2pass_path
        if not path.exists():
            return []
        return json.loads(path.read_text(encoding="utf-8"))

    def get_run_script(self) -> Optional[str]:
        if self.run_script_path.exists():
            return self.run_script_path.read_text(encoding="utf-8")
        return None

    def get_parser_script(self) -> Optional[str]:
        if self.parser_path.exists():
            return self.parser_path.read_text(encoding="utf-8")
        return None
