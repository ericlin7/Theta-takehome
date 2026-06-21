-- Task Bundle CLI — Supabase schema
-- Run this in the Supabase SQL Editor to create the required tables.

CREATE TABLE IF NOT EXISTS runs (
    id              TEXT PRIMARY KEY,
    command         TEXT NOT NULL,
    task_bundle_path TEXT NOT NULL,
    task_id         TEXT NOT NULL,
    repo_url        TEXT NOT NULL,
    commit_sha      TEXT NOT NULL,
    execution_mode  TEXT NOT NULL DEFAULT 'modal',
    status          TEXT NOT NULL DEFAULT 'pending',
    started_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    completed_at    TIMESTAMPTZ,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS test_results (
    id              BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    run_id          TEXT NOT NULL REFERENCES runs(id),
    test_category   TEXT NOT NULL,
    test_file       TEXT NOT NULL,
    phase           TEXT NOT NULL,
    passed          BOOLEAN NOT NULL,
    exit_code       INTEGER NOT NULL,
    stdout          TEXT DEFAULT '',
    stderr          TEXT DEFAULT '',
    duration_secs   DOUBLE PRECISION
);

CREATE INDEX IF NOT EXISTS idx_runs_task_id ON runs(task_id);
CREATE INDEX IF NOT EXISTS idx_runs_status ON runs(status);
CREATE INDEX IF NOT EXISTS idx_test_results_run_id ON test_results(run_id);
