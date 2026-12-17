"""SQLite persistence for evaluation service runs."""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path
from typing import Any
from uuid import uuid4

from .domain import EvalRun, EvalTask, now


_SCHEMA = """
CREATE TABLE IF NOT EXISTS evaluation_tasks (
  id TEXT PRIMARY KEY,
  name TEXT NOT NULL,
  task_json TEXT NOT NULL,
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_evaluation_tasks_updated
  ON evaluation_tasks(updated_at DESC);

CREATE TABLE IF NOT EXISTS evaluation_runs (
  id TEXT PRIMARY KEY,
  task_id TEXT NOT NULL,
  task_name TEXT NOT NULL,
  target_json TEXT,
  benchmark_id TEXT,
  status TEXT NOT NULL,
  created_at TEXT NOT NULL,
  started_at TEXT,
  ended_at TEXT,
  error TEXT,
  result_json TEXT,
  report_path TEXT,
  batch_id TEXT,
  trial_index INTEGER NOT NULL DEFAULT 0,
  trial_total INTEGER NOT NULL DEFAULT 1,
  pass_k INTEGER NOT NULL DEFAULT 1
);
CREATE INDEX IF NOT EXISTS idx_evaluation_runs_created
  ON evaluation_runs(created_at DESC);

CREATE TABLE IF NOT EXISTS official_benchmark_scores (
  id TEXT PRIMARY KEY,
  benchmark_id TEXT NOT NULL,
  target_id TEXT NOT NULL,
  target_label TEXT,
  agent TEXT,
  harness TEXT,
  source TEXT,
  score REAL NOT NULL,
  metric TEXT,
  method TEXT NOT NULL,
  samples INTEGER NOT NULL,
  details_json TEXT,
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL,
  UNIQUE(benchmark_id, target_id)
);
"""

_SUMMARY_COLUMNS = """
id, task_id, task_name, target_json, benchmark_id, status, created_at,
started_at, ended_at, error, report_path, batch_id, trial_index, trial_total, pass_k
"""


class EvalServiceStore:
    def __init__(self, path: Path | str) -> None:
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self._connect() as connection:
            connection.executescript(_SCHEMA)
            self._migrate(connection)
        self.fail_incomplete()

    @staticmethod
    def _migrate(connection: sqlite3.Connection) -> None:
        columns = {
            row["name"]
            for row in connection.execute("PRAGMA table_info(evaluation_runs)")
        }
        if "target_json" not in columns:
            connection.execute("ALTER TABLE evaluation_runs ADD COLUMN target_json TEXT")
        if "benchmark_id" not in columns:
            connection.execute("ALTER TABLE evaluation_runs ADD COLUMN benchmark_id TEXT")
        for name, ddl in (
            ("batch_id", "TEXT"),
            ("trial_index", "INTEGER NOT NULL DEFAULT 0"),
            ("trial_total", "INTEGER NOT NULL DEFAULT 1"),
            ("pass_k", "INTEGER NOT NULL DEFAULT 1"),
        ):
            if name not in columns:
                connection.execute(
                    f"ALTER TABLE evaluation_runs ADD COLUMN {name} {ddl}"
                )

    def _connect(self) -> sqlite3.Connection:
        connection = sqlite3.connect(self.path)
        connection.row_factory = sqlite3.Row
        return connection

    def create_run(
        self,
        task: EvalTask,
        *,
        target_json: str | None = None,
        benchmark_id: str | None = None,
        batch_id: str | None = None,
        trial_index: int = 0,
        trial_total: int = 1,
        pass_k: int = 1,
    ) -> dict[str, Any]:
        run_id = uuid4().hex
        created_at = now()
        with self._connect() as connection:
            connection.execute(
                "INSERT INTO evaluation_runs"
                " (id, task_id, task_name, target_json, benchmark_id, status,"
                "  created_at, batch_id, trial_index, trial_total, pass_k)"
                " VALUES (?, ?, ?, ?, ?, 'queued', ?, ?, ?, ?, ?)",
                (
                    run_id,
                    task.id,
                    task.name,
                    target_json,
                    benchmark_id,
                    created_at,
                    batch_id,
                    trial_index,
                    trial_total,
                    pass_k,
                ),
            )
        run = self.get_run(run_id)
        if run is None:
            raise RuntimeError("created evaluation run could not be read")
        return run

    def create_task(self, task: EvalTask) -> dict[str, Any]:
        created_at = now()
        with self._connect() as connection:
            connection.execute(
                "INSERT INTO evaluation_tasks"
                " (id, name, task_json, created_at, updated_at)"
                " VALUES (?, ?, ?, ?, ?)",
                (
                    task.id,
                    task.name,
                    task.model_dump_json(),
                    created_at,
                    created_at,
                ),
            )
        stored = self.get_task(task.id)
        if stored is None:
            raise RuntimeError("created evaluation task could not be read")
        return stored

    def task_ids(self) -> set[str]:
        with self._connect() as connection:
            rows = connection.execute("SELECT id FROM evaluation_tasks").fetchall()
        return {row["id"] for row in rows}

    def create_tasks(self, tasks: list[EvalTask]) -> int:
        """Bulk insert tasks, skipping ids that already exist.

        One connection and one transaction: importing a large benchmark (MMLU is
        14042 tasks) used to run one connect+commit per task and made every
        service start wait ~a minute.
        """
        if not tasks:
            return 0
        created_at = now()
        rows = [
            (
                task.id,
                task.name,
                task.model_dump_json(),
                created_at,
                created_at,
            )
            for task in tasks
        ]
        with self._connect() as connection:
            cursor = connection.executemany(
                "INSERT OR IGNORE INTO evaluation_tasks"
                " (id, name, task_json, created_at, updated_at)"
                " VALUES (?, ?, ?, ?, ?)",
                rows,
            )
            return cursor.rowcount if cursor.rowcount is not None and cursor.rowcount >= 0 else 0

    def get_task(self, task_id: str) -> dict[str, Any] | None:
        with self._connect() as connection:
            row = connection.execute(
                "SELECT * FROM evaluation_tasks WHERE id = ?", (task_id,)
            ).fetchone()
        return _task_row(row) if row is not None else None

    def list_tasks(self, *, limit: int = 200) -> list[dict[str, Any]]:
        with self._connect() as connection:
            rows = connection.execute(
                "SELECT * FROM evaluation_tasks"
                " ORDER BY updated_at DESC, rowid DESC LIMIT ?",
                (max(1, min(limit, 500)),),
            ).fetchall()
        return [_task_row(row) for row in rows]

    def delete_task(self, task_id: str) -> bool:
        with self._connect() as connection:
            cursor = connection.execute(
                "DELETE FROM evaluation_tasks WHERE id = ?", (task_id,)
            )
            return cursor.rowcount > 0

    def start_run(self, run_id: str) -> dict[str, Any]:
        with self._connect() as connection:
            connection.execute(
                "UPDATE evaluation_runs SET status = 'running', started_at = ?"
                " WHERE id = ? AND status = 'queued'",
                (now(), run_id),
            )
        return self._required(run_id)

    def complete_run(
        self,
        run: EvalRun,
        *,
        report_path: Path | str,
    ) -> dict[str, Any]:
        run_id = run.manifest.run_id
        with self._connect() as connection:
            connection.execute(
                "UPDATE evaluation_runs SET status = 'completed', ended_at = ?,"
                " error = NULL, result_json = ?, report_path = ? WHERE id = ?",
                (
                    now(),
                    run.model_dump_json(),
                    str(report_path),
                    run_id,
                ),
            )
        return self._required(run_id)

    def fail_run(self, run_id: str, error: str) -> dict[str, Any]:
        with self._connect() as connection:
            connection.execute(
                "UPDATE evaluation_runs SET status = 'failed', ended_at = ?,"
                " error = ? WHERE id = ?",
                (now(), error, run_id),
            )
        return self._required(run_id)

    def fail_incomplete(self) -> int:
        with self._connect() as connection:
            cursor = connection.execute(
                "UPDATE evaluation_runs SET status = 'failed', ended_at = ?,"
                " error = COALESCE(error, 'service restarted before run completed')"
                " WHERE status IN ('queued', 'running')",
                (now(),),
            )
            return cursor.rowcount

    def get_run(self, run_id: str) -> dict[str, Any] | None:
        with self._connect() as connection:
            row = connection.execute(
                "SELECT * FROM evaluation_runs WHERE id = ?", (run_id,)
            ).fetchone()
        return _row(row) if row is not None else None

    def list_runs(self, *, limit: int = 50) -> list[dict[str, Any]]:
        with self._connect() as connection:
            rows = connection.execute(
                f"SELECT {_SUMMARY_COLUMNS} FROM evaluation_runs"
                " ORDER BY created_at DESC, rowid DESC LIMIT ?",
                (max(1, min(limit, 200)),),
            ).fetchall()
        return [_row(row) for row in rows]

    def list_active_runs(self) -> list[dict[str, Any]]:
        with self._connect() as connection:
            rows = connection.execute(
                f"SELECT {_SUMMARY_COLUMNS} FROM evaluation_runs"
                " WHERE status IN ('queued', 'running')"
                " ORDER BY created_at DESC, rowid DESC"
            ).fetchall()
        return [_row(row) for row in rows]

    def benchmark_has_active_runs(self, benchmark_id: str) -> bool:
        with self._connect() as connection:
            row = connection.execute(
                "SELECT 1 FROM evaluation_runs WHERE benchmark_id = ?"
                " AND status IN ('queued', 'running') LIMIT 1",
                (benchmark_id,),
            ).fetchone()
        return row is not None

    def list_benchmark_runs(self, benchmark_id: str) -> list[dict[str, Any]]:
        with self._connect() as connection:
            rows = connection.execute(
                "SELECT * FROM evaluation_runs WHERE benchmark_id = ?"
                " AND status IN ('completed', 'failed')"
                " ORDER BY created_at DESC, rowid DESC",
                (benchmark_id,),
            ).fetchall()
        return [_row(row) for row in rows]

    def delete_benchmark_target_runs(
        self,
        benchmark_id: str,
        *,
        target_kind: str,
        target_id: str,
        agent_id: str | None = None,
        include_active: bool = False,
    ) -> list[dict[str, Any]]:
        if include_active:
            with self._connect() as connection:
                rows = connection.execute(
                    "SELECT * FROM evaluation_runs WHERE benchmark_id = ?"
                    " ORDER BY created_at DESC, rowid DESC",
                    (benchmark_id,),
                ).fetchall()
            candidates = [_row(row) for row in rows]
        else:
            candidates = self.list_benchmark_runs(benchmark_id)
        matches = []
        for run in candidates:
            target = run.get("target") or {}
            if (
                target.get("kind") == target_kind
                and target.get("target_id") == target_id
                and (target.get("agent_id") or None) == (agent_id or None)
            ):
                matches.append(run)
        ids = [run["id"] for run in matches]
        if ids:
            placeholders = ",".join("?" for _ in ids)
            with self._connect() as connection:
                connection.execute(
                    f"DELETE FROM evaluation_runs WHERE id IN ({placeholders})",
                    ids,
                )
        return matches

    def save_official_score(
        self,
        *,
        benchmark_id: str,
        target_id: str,
        target_label: str | None,
        agent: str | None,
        harness: str | None,
        source: str | None,
        score: float,
        metric: str | None,
        method: str,
        samples: int,
        details: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        now_value = now()
        with self._connect() as connection:
            connection.execute(
                "INSERT INTO official_benchmark_scores"
                " (id, benchmark_id, target_id, target_label, agent, harness,"
                "  source, score, metric, method, samples, details_json, created_at, updated_at)"
                " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)"
                " ON CONFLICT(benchmark_id, target_id) DO UPDATE SET"
                "  target_label = excluded.target_label,"
                "  agent = excluded.agent,"
                "  harness = excluded.harness,"
                "  source = excluded.source,"
                "  score = excluded.score,"
                "  metric = excluded.metric,"
                "  method = excluded.method,"
                "  samples = excluded.samples,"
                "  details_json = excluded.details_json,"
                "  updated_at = excluded.updated_at",
                (
                    uuid4().hex,
                    benchmark_id,
                    target_id,
                    target_label,
                    agent,
                    harness,
                    source,
                    score,
                    metric,
                    method,
                    samples,
                    json.dumps(details or {}, ensure_ascii=False),
                    now_value,
                    now_value,
                ),
            )
        record = self.get_official_score(benchmark_id, target_id)
        if record is None:
            raise RuntimeError("official score could not be read after save")
        return record

    def get_official_score(
        self, benchmark_id: str, target_id: str
    ) -> dict[str, Any] | None:
        with self._connect() as connection:
            row = connection.execute(
                "SELECT * FROM official_benchmark_scores"
                " WHERE benchmark_id = ? AND target_id = ?",
                (benchmark_id, target_id),
            ).fetchone()
        return _official_row(row) if row is not None else None

    def list_official_scores(self, benchmark_id: str) -> list[dict[str, Any]]:
        with self._connect() as connection:
            rows = connection.execute(
                "SELECT * FROM official_benchmark_scores"
                " WHERE benchmark_id = ? ORDER BY score DESC, updated_at DESC",
                (benchmark_id,),
            ).fetchall()
        return [_official_row(row) for row in rows]

    def delete_official_score(self, benchmark_id: str, target_id: str) -> bool:
        with self._connect() as connection:
            cursor = connection.execute(
                "DELETE FROM official_benchmark_scores"
                " WHERE benchmark_id = ? AND target_id = ?",
                (benchmark_id, target_id),
            )
            return cursor.rowcount > 0

    def _required(self, run_id: str) -> dict[str, Any]:
        run = self.get_run(run_id)
        if run is None:
            raise KeyError(run_id)
        return run


def _row(row: sqlite3.Row) -> dict[str, Any]:
    value = dict(row)
    raw = value.pop("result_json", None)
    value["result"] = json.loads(raw) if raw else None
    raw_target = value.pop("target_json", None)
    value["target"] = json.loads(raw_target) if raw_target else None
    return value


def _official_row(row: sqlite3.Row) -> dict[str, Any]:
    value = dict(row)
    raw = value.pop("details_json", None)
    value["details"] = json.loads(raw) if raw else {}
    return value


def _task_row(row: sqlite3.Row) -> dict[str, Any]:
    value = dict(row)
    value["task"] = json.loads(value.pop("task_json"))
    return value
