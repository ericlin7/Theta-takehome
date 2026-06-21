from __future__ import annotations

import json
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

import modal

from task_bundle.bundle import Bundle, BundleError
from task_bundle.db import Database
from task_bundle.models import CategoryResults, TestResult

APP_NAME = "task-bundle"


def get_app() -> modal.App:
    return modal.App.lookup(APP_NAME, create_if_missing=True)


def image_from_docker(docker_id: str) -> modal.Image:
    return (
        modal.Image.from_registry(docker_id)
        .run_commands("apt update")
        .apt_install(
            "git",
        )
    )


def apply_diff(sandbox: modal.Sandbox, diff_content: str, label: str, repo_dir: str) -> bool:
    diff_path = f"/tmp/{label}.diff"
    sandbox.filesystem.write_text(diff_content.replace("\r\n", "\n"), diff_path)
    proc = sandbox.exec("bash", "-c", f"cd {repo_dir} && git apply -v {diff_path}")
    stderr = "".join(proc.stderr)
    proc.wait()
    if proc.returncode != 0:
        proc = sandbox.exec("bash", "-c", f"cd {repo_dir} && patch --batch --fuzz=5 -p1 -i {diff_path}")
        stderr = "".join(proc.stderr)
        proc.wait()
        if proc.returncode != 0:
            print(f"  apply stderr: {stderr[:300]}")
    return proc.returncode == 0


def run_eval(
    sandbox: modal.Sandbox,
    test_names: list[str],
    category: str,
    phase: str,
    db: Database,
    run_id: str,
    repo_dir: str,
    eval_script: str = "",
    parse_script: str = "",
) -> CategoryResults:
    sandbox.filesystem.write_text(eval_script.replace("\r\n", "\n"), "/workspace/run_script.sh")
    sandbox.filesystem.write_text(parse_script.replace("\r\n", "\n"), "/workspace/parser.py")
    sandbox.filesystem.write_text(json.dumps(test_names), "/workspace/test_names.json")

    test_args = " ".join(f"'{t}'" for t in test_names)
    run_command = (
        f"bash /workspace/run_script.sh {test_args} "
        f"> /workspace/stdout.log 2> /workspace/stderr.log"
    )

    start = time.time()
    proc = sandbox.exec("bash", "-c", run_command)
    "".join(proc.stdout)
    "".join(proc.stderr)
    proc.wait()
    exit_code = proc.returncode
    duration = round(time.time() - start, 2)

    stdout = sandbox.filesystem.read_text("/workspace/stdout.log")
    stderr = sandbox.filesystem.read_text("/workspace/stderr.log")

    proc = sandbox.exec("python", "/workspace/parser.py")
    parse_stdout = "".join(proc.stdout)
    proc.wait()
    parse_exit = proc.returncode

    results = []
    if parse_exit == 0 and parse_stdout.strip():
        try:
            parsed = json.loads(parse_stdout.strip())
            for entry in parsed:
                results.append(TestResult(
                    name=entry["name"],
                    category=category,
                    phase=phase,
                    passed=entry["passed"],
                    exit_code=exit_code,
                    stdout=stdout,
                    stderr=stderr,
                    duration_secs=duration,
                ))
        except (json.JSONDecodeError, KeyError) as e:
            print(f"  WARNING: parser output invalid ({e}), falling back to exit code")

    if not results:
        for test_name in test_names:
            results.append(TestResult(
                name=test_name,
                category=category,
                phase=phase,
                passed=exit_code == 0,
                exit_code=exit_code,
                stdout=stdout,
                stderr=stderr,
                duration_secs=duration,
            ))

    for r in results:
        db.add_test_result(
            run_id=run_id,
            test_category=category,
            test_file=r.name,
            phase=phase,
            passed=r.passed,
            exit_code=r.exit_code,
            stdout=stdout[:5000],
            stderr=stderr[:5000],
            duration_secs=duration,
        )

    return CategoryResults(
        total=len(results),
        passed=sum(1 for r in results if r.passed),
        failed=sum(1 for r in results if not r.passed),
        tests=results,
    )


def print_results_table(
    title: str,
    results: dict[str, CategoryResults],
    expected: Optional[dict[str, bool]] = None,
):
    print(f"\n{'=' * 60}")
    print(f"  {title}")
    print(f"{'=' * 60}")
    for cat, cat_results in results.items():
        for t in cat_results.tests:
            passed_str = "PASS" if t.passed else "FAIL"
            line = f"  [{cat}] {t.name} -> {passed_str}"
            if expected:
                exp = "PASS" if expected.get(cat, True) else "FAIL"
                ok = "OK" if t.passed == expected.get(cat, True) else "MISMATCH"
                line += f"  (expected: {exp}, {ok})"
            print(line)
    print(f"{'=' * 60}")


def run_init(bundle_path: Path) -> str:
    run_id = str(uuid.uuid4())[:8]
    db = Database()
    bundle = Bundle(bundle_path)

    if not bundle.task_json_path.exists():
        raise BundleError(f"task.json not found at {bundle.task_json_path}")

    meta = bundle.metadata
    repo_dir = meta.repo_dir

    db.create_run(
        run_id=run_id,
        command="init",
        bundle_path=str(bundle_path),
        task_id=meta.docker_id,
        repo_url=meta.repo,
        commit_sha=meta.base_commit,
    )

    print(f"\nInitializing bundle")
    print(f"  Docker image: {meta.docker_id}")
    print(f"  Repo:         {meta.repo}")
    print(f"  Commit:       {meta.base_commit}")
    print(f"  Repo dir:     {repo_dir}")

    print("\nSpinning up sandbox from Docker image...")
    app = get_app()
    image = image_from_docker(meta.docker_id)
    sandbox = modal.Sandbox.create(app=app, image=image, timeout=600)

    try:
        print("Verifying repo state...")
        proc = sandbox.exec("bash", "-c", f"cd {repo_dir} && git log --oneline -1")
        stdout = "".join(proc.stdout)
        stderr = "".join(proc.stderr)
        proc.wait()
        if proc.returncode == 0:
            print(f"  HEAD: {stdout.strip()}")
        else:
            print(f"ERROR: Repo not found at {repo_dir}")
            db.update_run_status(run_id, "failed")
            raise RuntimeError(f"No repo at {repo_dir}: {stderr}")

        print("Applying test patch...")
        testpatch = bundle.get_testpatch()
        if apply_diff(sandbox, testpatch, "testpatch", repo_dir):
            print("  Test patch applied")
        else:
            print("  ERROR: Test patch failed to apply")

        print("Checking tests exist...")
        f2p = bundle.get_test_names("fail2pass")
        p2p = bundle.get_test_names("pass2pass")
        print(f"  fail2pass: {len(f2p)} tests")
        print(f"  pass2pass: {len(p2p)} tests")

    finally:
        sandbox.terminate()

    db.update_run_status(run_id, "completed")

    print(f"\nBundle initialized!")
    print(f"  Run ID: {run_id}")

    return run_id


def run_validate(
    bundle_path: Path,
    timeout: int = 300,
    check_patch: bool = False,
) -> str:
    run_id = str(uuid.uuid4())[:8]
    db = Database()
    bundle = Bundle(bundle_path)

    errors = bundle.validate_structure()
    if errors:
        for e in errors:
            print(f"  Error: {e}")
        raise BundleError(f"Bundle validation failed with {len(errors)} error(s)")

    meta = bundle.metadata
    repo_dir = meta.repo_dir

    db.create_run(
        run_id=run_id,
        command="validate",
        bundle_path=str(bundle_path),
        task_id=meta.docker_id,
        repo_url=meta.repo,
        commit_sha=meta.base_commit,
    )
    db.update_run_status(run_id, "running")
    start = time.time()

    print(f"\nValidating: {meta.docker_id}")
    app = get_app()
    image = image_from_docker(meta.docker_id)
    sandbox = modal.Sandbox.create(app=app, image=image, timeout=900)

    try:
        print("Applying test patch...")
        testpatch = bundle.get_testpatch()
        if not apply_diff(sandbox, testpatch, "testpatch", repo_dir):
            raise RuntimeError("Failed to apply testpatch.diff")

        f2p_names = bundle.get_test_names("fail2pass")
        p2p_names = bundle.get_test_names("pass2pass")

        print("\nRunning baseline tests (before fix)...")

        print("  Running pass2pass tests (should PASS)...")
        p2p = run_eval(sandbox, p2p_names, "pass2pass", "baseline", db, run_id, repo_dir,
                        eval_script=meta.eval_script, parse_script=meta.parse_script)

        print("  Running fail2pass tests (should FAIL)...")
        f2p = run_eval(sandbox, f2p_names, "fail2pass", "baseline", db, run_id, repo_dir,
                        eval_script=meta.eval_script, parse_script=meta.parse_script)

        baseline_results = {"pass2pass": p2p, "fail2pass": f2p}
        print_results_table(
            "Baseline Validation",
            baseline_results,
            expected={"pass2pass": True, "fail2pass": False},
        )

        baseline_ok = (
            all(t.passed for t in p2p.tests)
            and all(not t.passed for t in f2p.tests)
        )

        if check_patch:
            print("\nApplying golden patch and re-testing...")
            patch_content = bundle.get_patch()
            if apply_diff(sandbox, patch_content, "golden_patch", repo_dir):
                p2p_patched = run_eval(sandbox, p2p_names, "pass2pass", "patched", db, run_id, repo_dir,
                                      eval_script=meta.eval_script, parse_script=meta.parse_script)
                f2p_patched = run_eval(sandbox, f2p_names, "fail2pass", "patched", db, run_id, repo_dir,
                                       eval_script=meta.eval_script, parse_script=meta.parse_script)
                print_results_table(
                    "Post-Patch Validation",
                    {"pass2pass": p2p_patched, "fail2pass": f2p_patched},
                    expected={"pass2pass": True, "fail2pass": True},
                )
            else:
                print("ERROR: Failed to apply golden patch")

    finally:
        sandbox.terminate()

    elapsed = time.time() - start
    status = "completed" if baseline_ok else "failed"
    db.update_run_status(run_id, status)

    if baseline_ok:
        print(f"\nBaseline validation passed!")
    else:
        print(f"\nBaseline validation failed!")
        if not all(t.passed for t in p2p.tests):
            print("  Some pass2pass tests failed on baseline")
        if not all(not t.passed for t in f2p.tests):
            print("  Some fail2pass tests passed on baseline")

    print(f"  Run ID: {run_id}")
    print(f"  Duration: {round(elapsed, 1)}s")

    return run_id


def run_solve(
    bundle_path: Path,
    solver_name: str = "stub",
    model: str = "claude-sonnet-4-6",
    max_tokens: int = 16000,
    timeout: int = 300,
    output_dir: Optional[Path] = None,
) -> str:
    from task_bundle.solver import get_solver

    run_id = str(uuid.uuid4())[:8]
    db = Database()
    bundle = Bundle(bundle_path)

    errors = bundle.validate_structure()
    if errors:
        for e in errors:
            print(f"  Error: {e}")
        raise BundleError(f"Bundle validation failed with {len(errors)} error(s)")

    meta = bundle.metadata
    repo_dir = meta.repo_dir
    solver = get_solver(solver_name, bundle_path, model=model, max_tokens=max_tokens)

    db.create_run(
        run_id=run_id,
        command="run",
        bundle_path=str(bundle_path),
        task_id=meta.docker_id,
        repo_url=meta.repo,
        commit_sha=meta.base_commit,
    )
    db.update_run_status(run_id, "running")
    start = time.time()

    print(f"\nRunning solver: {meta.docker_id}")
    print(f"  Solver: {solver_name}")
    app = get_app()
    image = image_from_docker(meta.docker_id)
    sandbox = modal.Sandbox.create(app=app, image=image, timeout=900)

    try:
        description = bundle.get_description()
        proc = sandbox.exec("bash", "-c", f"cd {repo_dir} && find . -type f -not -path './.git/*' | head -200")
        repo_context = "".join(proc.stdout)
        "".join(proc.stderr)
        proc.wait()

        print("Running solver...")
        patch_content, usage = solver.solve(description, repo_context)

        print("Applying solver patch...")
        patch_applied = apply_diff(sandbox, patch_content, "solver_patch", repo_dir)
        if not patch_applied:
            print("ERROR: Failed to apply solver patch")

        print("Applying test patch...")
        testpatch = bundle.get_testpatch()
        apply_diff(sandbox, testpatch, "testpatch", repo_dir)

        f2p_names = bundle.get_test_names("fail2pass")
        p2p_names = bundle.get_test_names("pass2pass")

        print("\nRunning tests on solver solution...")
        f2p = run_eval(sandbox, f2p_names, "fail2pass", "patched", db, run_id, repo_dir,
                       eval_script=meta.eval_script, parse_script=meta.parse_script)
        p2p = run_eval(sandbox, p2p_names, "pass2pass", "patched", db, run_id, repo_dir,
                       eval_script=meta.eval_script, parse_script=meta.parse_script)

    finally:
        sandbox.terminate()

    results = {"fail2pass": f2p, "pass2pass": p2p}
    print_results_table("Solver Results", results)

    elapsed = time.time() - start
    resolved = (
        patch_applied
        and all(t.passed for t in f2p.tests)
        and all(t.passed for t in p2p.tests)
    )

    artifact = {
        "run_id": run_id,
        "task_id": meta.docker_id,
        "command": "run",
        "solver": solver_name,
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "patch_applied": patch_applied,
        "results": {
            cat: {
                "total": cr.total,
                "passed": cr.passed,
                "failed": cr.failed,
                "tests": [t.model_dump() for t in cr.tests],
            }
            for cat, cr in results.items()
        },
        "resolved": resolved,
        "solver_usage": usage,
        "duration_secs": round(elapsed, 2),
    }

    out_dir = output_dir or bundle.results_dir
    out_dir.mkdir(parents=True, exist_ok=True)
    results_path = out_dir / f"evaluation_{run_id}.json"
    results_path.write_text(json.dumps(artifact, indent=2), encoding="utf-8")

    if resolved:
        print(f"\nTask resolved! All tests pass.")
    else:
        print(f"\nTask not fully resolved.")

    print(f"  Run ID:   {run_id}")
    print(f"  Results:  {results_path}")
    print(f"  Duration: {round(elapsed, 1)}s")

    return run_id
