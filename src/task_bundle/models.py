from __future__ import annotations

import json
from typing import Optional

from pydantic import BaseModel


class TaskMetadata(BaseModel):
    docker_id: str
    repo: str
    base_commit: str
    repo_dir: str = "/testbed"
    eval_script: str
    parse_script: str


class TestResult(BaseModel):
    name: str
    category: str
    phase: str
    passed: bool
    exit_code: int
    stdout: str = ""
    stderr: str = ""
    duration_secs: Optional[float] = None


class CategoryResults(BaseModel):
    total: int
    passed: int
    failed: int
    tests: list[TestResult]
