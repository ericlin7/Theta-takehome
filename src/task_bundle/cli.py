from __future__ import annotations

from pathlib import Path

import click

from task_bundle.bundle import Bundle
from task_bundle.db import Database
from task_bundle.modal_runner import run_init, run_validate


@click.group()
@click.version_option(version="0.1.0")
def cli():
    """Task Bundle CLI — manage LLM coding benchmark tasks."""
    pass


@cli.command()
@click.argument("bundle_path", type=click.Path(exists=True))
def init(bundle_path):
    """Initialize a task bundle — pull image, apply test patch, verify setup."""
    try:
        run_init(bundle_path=Path(bundle_path))
    except Exception as e:
        print(f"Error: {e}")
        raise SystemExit(1)


@cli.command()
@click.argument("bundle_path", type=click.Path(exists=True))
@click.option("--timeout", default=300, help="Per-test timeout in seconds")
@click.option("--check-patch", is_flag=True, help="Also verify golden patch fixes the issue")
def validate(bundle_path, timeout, check_patch):
    """Validate a task bundle by running baseline tests."""
    try:
        run_validate(
            bundle_path=Path(bundle_path),
            timeout=timeout,
            check_patch=check_patch,
        )
    except Exception as e:
        print(f"Error: {e}")
        raise SystemExit(1)


@cli.command()
@click.argument("bundle_path", type=click.Path(exists=True))
@click.option("--solver", default="stub", help="Solver to use: stub, patch, anthropic")
@click.option("--model", default="claude-sonnet-4-6", help="Model ID (for anthropic solver)")
@click.option("--max-tokens", default=16000, help="Max tokens (for anthropic solver)")
@click.option("--timeout", default=300, help="Per-test timeout in seconds")
@click.option("--output", "output_dir", type=click.Path(), default=None, help="Output directory for results")
def run(bundle_path, solver, model, max_tokens, timeout, output_dir):
    """Run a solver against the task and evaluate the solution."""
    from task_bundle.modal_runner import run_solve
    try:
        run_solve(
            bundle_path=Path(bundle_path),
            solver_name=solver,
            model=model,
            max_tokens=max_tokens,
            timeout=timeout,
            output_dir=Path(output_dir) if output_dir else None,
        )
    except Exception as e:
        print(f"Error: {e}")
        raise SystemExit(1)


@cli.command("list")
@click.option("--status", default=None, help="Filter by status")
@click.option("--task-id", default=None, help="Filter by task ID")
@click.option("--command", "cmd_filter", default=None, help="Filter by command")
def list_runs(status, task_id, cmd_filter):
    """List past runs from the database."""
    db = Database()
    runs = db.list_runs(status=status, task_id=task_id, command=cmd_filter)

    if not runs:
        print("No runs found.")
        return

    print(f"\n{'Run ID':<12} {'Command':<10} {'Task ID':<50} {'Status':<12} {'Started'}")
    print("-" * 110)
    for r in runs:
        print(f"{r['id']:<12} {r['command']:<10} {r['task_id']:<50} {r['status']:<12} {r.get('started_at', '')[:19]}")


@cli.command()
@click.argument("run_id")
def show(run_id):
    """Show detailed results for a specific run."""
    db = Database()
    run_data = db.get_run(run_id)
    if not run_data:
        print(f"Run '{run_id}' not found.")
        raise SystemExit(1)

    print(f"\nRun {run_id}")
    print(f"  Command:   {run_data.get('command')}")
    print(f"  Task ID:   {run_data.get('task_id')}")
    print(f"  Repo:      {run_data.get('repo_url')}")
    print(f"  Commit:    {run_data.get('commit_sha')}")
    print(f"  Status:    {run_data.get('status')}")
    print(f"  Started:   {run_data.get('started_at')}")
    if run_data.get("completed_at"):
        print(f"  Completed: {run_data['completed_at']}")

    test_results = db.get_test_results(run_id)
    if test_results:
        print(f"\n  {'Category':<12} {'Test':<60} {'Phase':<10} {'Passed':<8} {'Exit':<6} {'Duration'}")
        print("  " + "-" * 110)
        for tr in test_results:
            passed_str = "YES" if tr.get("passed") else "NO"
            dur = f"{tr['duration_secs']:.2f}s" if tr.get("duration_secs") else "-"
            print(f"  {tr.get('test_category', ''):<12} {tr.get('test_file', ''):<60} {tr.get('phase', ''):<10} {passed_str:<8} {tr.get('exit_code', ''):<6} {dur}")


@cli.command()
@click.argument("bundle_path", type=click.Path(exists=True))
def inspect(bundle_path):
    """Validate bundle structure without running tests."""
    bundle = Bundle(Path(bundle_path))
    errors = bundle.validate_structure()

    if errors:
        print(f"Bundle has {len(errors)} issue(s):")
        for e in errors:
            print(f"  - {e}")
        raise SystemExit(1)

    meta = bundle.metadata
    f2p = bundle.get_test_names("fail2pass")
    p2p = bundle.get_test_names("pass2pass")

    print(f"\nBundle is valid!")
    print(f"  Docker image:    {meta.docker_id}")
    print(f"  Repo:            {meta.repo}")
    print(f"  Commit:          {meta.base_commit}")
    print(f"  Fail2pass tests: {len(f2p)}")
    print(f"  Pass2pass tests: {len(p2p)}")
