# Task Bundle CLI

CLI tool for managing LLM coding benchmark tasks (SWE-bench style). Uses **Modal** for containerized execution and **Supabase** for persistence.

## How it works

Each task is a **bundle** — a directory containing everything needed to evaluate an LLM on a coding task:

```
my-task/
  task.json          # Docker image ID, repo URL, base commit
  description.md     # Problem statement shown to the LLM
  patch.diff         # Golden patch (the correct fix)
  testpatch.diff     # Diff that adds test cases into the repo
  tests/
    fail2pass        # JSON array of test names that should FAIL before fix, PASS after
    pass2pass        # JSON array of test names that should PASS both before and after
```

The CLI spins up a Modal sandbox from the Docker image (which has the repo + all dependencies pre-installed), applies the test patch, and runs the tests. No local Docker needed.

```mermaid
flowchart LR
    Bundle[Bundle] -->|description| Solver[Solver]
    Solver -->|API call| OR[OpenRouter]
    OR -->|patch diff| Solver
    Bundle -->|test patch + scripts| Sandbox[Modal Sandbox]
    Solver -->|solver patch| Sandbox
    Sandbox -->|run tests| Results[Pass / Fail]
    Results -->|store| DB[(Supabase)]
```

## Setup

### Prerequisites

- Python 3.12+
- [Modal](https://modal.com) account — `pip install modal && python -m modal token new`
- [Supabase](https://supabase.com) project

### Install

```bash
pip install -e .
```

### Environment

Create a `.env` file:

```
SUPABASE_URL=https://your-project.supabase.co
SUPABASE_KEY=your-service-role-key
OPENROUTER_API_KEY=sk-or-...
```

### Database

Run `supabase_schema.sql` in the Supabase SQL Editor to create the `runs` and `test_results` tables.

## Commands

### `task init <bundle_path>`

Spins up a sandbox from the Docker image, verifies the repo exists, applies the test patch, and checks that test names resolve.

```bash
python -m task_bundle init examples/astropy-12907
```

### `task validate <bundle_path>`

Applies the test patch, then runs both test suites on the unpatched repo:
- **pass2pass** tests should all PASS
- **fail2pass** tests should all FAIL

```bash
python -m task_bundle validate examples/astropy-12907
```

With `--check-patch`, also applies the golden patch and verifies all tests pass:

```bash
python -m task_bundle validate examples/astropy-12907 --check-patch
```

### `task run <bundle_path>`

Runs a solver against the task, applies its patch, then runs both test suites. The solver sees `description.md` and repo context but never the test patch or test names.

```bash
# Stub solver — uses golden patch.diff (no API keys needed)
python -m task_bundle run examples/astropy-12907 --solver stub

# OpenRouter solver — calls any model via OpenRouter
python -m task_bundle run examples/astropy-12907 --solver openrouter --model deepseek/deepseek-v4-flash
```

The solver layer is provider-agnostic. Implement the `Solver` interface in `solver.py` to add new providers. Available solvers:

- `stub` — returns the golden `patch.diff` (default, for testing the pipeline)
- `patch` — returns a specified patch file
- `openrouter` — calls any model via [OpenRouter](https://openrouter.ai)

Produces `results/evaluation_<run_id>.json`.

### `task list`

Query past runs from Supabase.

```bash
python -m task_bundle list
python -m task_bundle list --status completed
```

### `task show <run_id>`

Show detailed results for a specific run, including per-test pass/fail.

```bash
python -m task_bundle show c380a84e
```

### `task inspect <bundle_path>`

Validate bundle structure without spinning up a sandbox.

```bash
python -m task_bundle inspect examples/astropy-12907
```

## Example bundle

`examples/astropy-12907/` contains a real SWE-bench Verified task — a bug in astropy's `separability_matrix` for nested CompoundModels.

```bash
python -m task_bundle init examples/astropy-12907
python -m task_bundle validate examples/astropy-12907 --check-patch
python -m task_bundle list
python -m task_bundle show <run_id>
```

## task.json format

```json
{
  "docker_id": "swebench/sweb.eval.x86_64.astropy_1776_astropy-12907",
  "repo": "https://github.com/astropy/astropy.git",
  "base_commit": "d16bfe05a744909de4b27f5875fe0d4ed41ce607",
  "repo_dir": "/testbed"
}
```

- `docker_id` — pre-built Docker image with repo + dependencies installed
- `repo` — git repository URL
- `base_commit` — commit SHA the task is based on
- `repo_dir` — where the repo lives inside the container (defaults to `/testbed`)

Using pre-built Docker images means the CLI works with any language, test framework, or dependency setup — the image handles all of that.
