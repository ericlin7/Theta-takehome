from __future__ import annotations

from datetime import datetime, timezone
from typing import Optional

from supabase import create_client

from task_bundle.config import SUPABASE_URL, SUPABASE_KEY


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _get_client():
    if not SUPABASE_URL or not SUPABASE_KEY:
        raise RuntimeError(
            "SUPABASE_URL and SUPABASE_KEY must be set. "
            "See .env.example for details."
        )
    return create_client(SUPABASE_URL, SUPABASE_KEY)


class Database:
    def __init__(self):
        self.client = _get_client()

    def create_run(
        self,
        run_id: str,
        command: str,
        bundle_path: str,
        task_id: str,
        repo_url: str,
        commit_sha: str,
        execution_mode: str = "modal",
    ) -> dict:
        row = {
            "id": run_id,
            "command": command,
            "task_bundle_path": bundle_path,
            "task_id": task_id,
            "repo_url": repo_url,
            "commit_sha": commit_sha,
            "execution_mode": execution_mode,
            "status": "pending",
            "started_at": _now(),
        }
        result = self.client.table("runs").insert(row).execute()
        return result.data[0] if result.data else row

    def update_run_status(self, run_id: str, status: str) -> None:
        update = {"status": status}
        if status in ("completed", "failed", "error"):
            update["completed_at"] = _now()
        self.client.table("runs").update(update).eq("id", run_id).execute()

    def add_test_result(
        self,
        run_id: str,
        test_category: str,
        test_file: str,
        phase: str,
        passed: bool,
        exit_code: int,
        stdout: str = "",
        stderr: str = "",
        duration_secs: Optional[float] = None,
    ) -> None:
        row = {
            "run_id": run_id,
            "test_category": test_category,
            "test_file": test_file,
            "phase": phase,
            "passed": passed,
            "exit_code": exit_code,
            "stdout": stdout[:10000],
            "stderr": stderr[:10000],
            "duration_secs": duration_secs,
        }
        self.client.table("test_results").insert(row).execute()

    def get_run(self, run_id: str) -> Optional[dict]:
        result = self.client.table("runs").select("*").eq("id", run_id).execute()
        return result.data[0] if result.data else None

    def get_test_results(self, run_id: str) -> list[dict]:
        result = (
            self.client.table("test_results")
            .select("*")
            .eq("run_id", run_id)
            .order("id")
            .execute()
        )
        return result.data or []

    def list_runs(
        self,
        status: Optional[str] = None,
        task_id: Optional[str] = None,
        command: Optional[str] = None,
    ) -> list[dict]:
        query = self.client.table("runs").select("*")
        if status:
            query = query.eq("status", status)
        if task_id:
            query = query.eq("task_id", task_id)
        if command:
            query = query.eq("command", command)
        result = query.order("started_at", desc=True).execute()
        return result.data or []
