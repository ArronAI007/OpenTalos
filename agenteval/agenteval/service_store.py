"""SQLite persistence for evaluation service runs."""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path
from typing import Any
from uuid import uuid4

from .domain import EvalRun, EvalTask, now


_SCHEMA = """
CREATE TABLE IF NOT EXISTS evaluation_runs (
  id TEXT PRIMARY KEY,
  task_id TEXT NOT NULL,
  task_name TEXT NOT NULL,
  status TEXT NOT NULL,
  created_at TEXT NOT NULL,
  started_at TEXT,
  ended_at TEXT,
  error TEXT,
  result_json TEXT,
  report_path TEXT
);
CREATE INDEX IF NOT EXISTS idx_evaluation_runs_created
  ON evaluation_runs(created_at DESC);
"""

_SUMMARY_COLUMNS = """
id, task_id, task_name, status, created_at, started_at, ended_at, error, report_path
"""


class EvalServiceStore:
    def __init__(self, path: Path | str) -> None:
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self._connect() as connection:
            connection.executescript(_SCHEMA)
        self.fail_incomplete()

    def _connect(self) -> sqlite3.Connection:
        connection = sqlite3.connect(self.path)
        connection.row_factory = sqlite3.Row
        return connection

    def create_run(self, task: EvalTask) -> dict[str, Any]:
        run_id = uuid4().hex
        created_at = now()
        with self._connect() as connection:
            connection.execute(
                "INSERT INTO evaluation_runs"
                " (id, task_id, task_name, status, created_at)"
                " VALUES (?, ?, ?, 'queued', ?)",
                (run_id, task.id, task.name, created_at),
            )
        run = self.get_run(run_id)
        if run is None:
            raise RuntimeError("created evaluation run could not be read")
        return run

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
        return [dict(row) for row in rows]

    def _required(self, run_id: str) -> dict[str, Any]:
        run = self.get_run(run_id)
        if run is None:
            raise KeyError(run_id)
        return run


def _row(row: sqlite3.Row) -> dict[str, Any]:
    value = dict(row)
    raw = value.pop("result_json", None)
    value["result"] = json.loads(raw) if raw else None
    return value
