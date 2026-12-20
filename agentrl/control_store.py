"""Persistence for capture runs, canonical episodes, datasets and training jobs."""

from __future__ import annotations

import json
import sqlite3
import uuid
from pathlib import Path
from typing import Any

from domain import now


_SCHEMA = """
CREATE TABLE IF NOT EXISTS capture_runs (
  id TEXT PRIMARY KEY,
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL,
  harness TEXT NOT NULL,
  name TEXT NOT NULL,
  status TEXT NOT NULL,
  config TEXT NOT NULL,
  manifest TEXT NOT NULL,
  episode_count INTEGER NOT NULL DEFAULT 0,
  error TEXT
);
CREATE TABLE IF NOT EXISTS episodes (
  id TEXT PRIMARY KEY,
  capture_run_id TEXT NOT NULL,
  task_id TEXT NOT NULL,
  digest TEXT NOT NULL,
  created_at TEXT NOT NULL,
  payload TEXT NOT NULL,
  FOREIGN KEY(capture_run_id) REFERENCES capture_runs(id) ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS episodes_capture_run_idx
  ON episodes(capture_run_id, created_at);
CREATE TABLE IF NOT EXISTS datasets (
  id TEXT PRIMARY KEY,
  created_at TEXT NOT NULL,
  name TEXT NOT NULL,
  harness TEXT NOT NULL,
  status TEXT NOT NULL,
  episode_count INTEGER NOT NULL,
  digest TEXT NOT NULL,
  path TEXT NOT NULL,
  manifest TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS training_jobs (
  id TEXT PRIMARY KEY,
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL,
  dataset_id TEXT NOT NULL,
  harness TEXT NOT NULL,
  backend TEXT NOT NULL,
  algorithm TEXT NOT NULL,
  status TEXT NOT NULL,
  external_id TEXT,
  manifest TEXT NOT NULL,
  metrics TEXT NOT NULL DEFAULT '{}',
  artifacts TEXT NOT NULL DEFAULT '[]',
  error TEXT,
  FOREIGN KEY(dataset_id) REFERENCES datasets(id) ON DELETE RESTRICT
);
CREATE TABLE IF NOT EXISTS evaluations (
  id TEXT PRIMARY KEY,
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL,
  training_job_id TEXT NOT NULL,
  dataset_id TEXT NOT NULL,
  harness TEXT NOT NULL,
  name TEXT NOT NULL,
  status TEXT NOT NULL,
  external_id TEXT,
  baseline_model TEXT NOT NULL,
  candidate_model TEXT,
  manifest TEXT NOT NULL,
  metrics TEXT NOT NULL DEFAULT '{}',
  cases TEXT NOT NULL DEFAULT '[]',
  artifacts TEXT NOT NULL DEFAULT '[]',
  gates TEXT NOT NULL DEFAULT '{}',
  release_status TEXT NOT NULL DEFAULT 'candidate',
  release_label TEXT,
  error TEXT,
  FOREIGN KEY(training_job_id) REFERENCES training_jobs(id) ON DELETE RESTRICT,
  FOREIGN KEY(dataset_id) REFERENCES datasets(id) ON DELETE RESTRICT
);
CREATE TABLE IF NOT EXISTS model_releases (
  id TEXT PRIMARY KEY,
  created_at TEXT NOT NULL,
  evaluation_id TEXT NOT NULL,
  label TEXT NOT NULL UNIQUE,
  registry TEXT NOT NULL,
  revision TEXT NOT NULL,
  digest TEXT NOT NULL,
  artifact_name TEXT NOT NULL,
  channel TEXT NOT NULL,
  manifest TEXT NOT NULL,
  active INTEGER NOT NULL DEFAULT 0,
  FOREIGN KEY(evaluation_id) REFERENCES evaluations(id) ON DELETE RESTRICT
);
CREATE INDEX IF NOT EXISTS model_releases_channel_idx
  ON model_releases(channel, active);
"""


class AgentRLControlStore:
    def __init__(self, path: Path) -> None:
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self._connect() as connection:
            connection.executescript(_SCHEMA)
            _ensure_column(
                connection,
                table="evaluations",
                column="gates",
                declaration="TEXT NOT NULL DEFAULT '{}'",
            )

    def _connect(self) -> sqlite3.Connection:
        connection = sqlite3.connect(self.path)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys = ON")
        return connection

    def create_capture_run(
        self,
        *,
        harness: str,
        name: str,
        config: dict[str, Any],
        manifest: dict[str, Any],
    ) -> dict[str, Any]:
        run_id = uuid.uuid4().hex
        timestamp = now()
        with self._connect() as connection:
            connection.execute(
                "INSERT INTO capture_runs"
                " (id, created_at, updated_at, harness, name, status, config,"
                " manifest, episode_count, error)"
                " VALUES (?, ?, ?, ?, ?, 'capturing', ?, ?, 0, NULL)",
                (
                    run_id,
                    timestamp,
                    timestamp,
                    harness,
                    name,
                    _json(config),
                    _json(manifest),
                ),
            )
        return self.get_capture_run(run_id)

    def get_capture_run(self, run_id: str) -> dict[str, Any] | None:
        with self._connect() as connection:
            row = connection.execute(
                "SELECT * FROM capture_runs WHERE id = ?", (run_id,)
            ).fetchone()
        return _capture_row(row) if row else None

    def update_capture_manifest(
        self, run_id: str, manifest: dict[str, Any]
    ) -> dict[str, Any] | None:
        with self._connect() as connection:
            cursor = connection.execute(
                "UPDATE capture_runs SET manifest = ?, updated_at = ? WHERE id = ?",
                (_json(manifest), now(), run_id),
            )
            if cursor.rowcount == 0:
                return None
        return self.get_capture_run(run_id)

    def list_capture_runs(self) -> list[dict[str, Any]]:
        with self._connect() as connection:
            rows = connection.execute(
                "SELECT * FROM capture_runs ORDER BY created_at DESC, rowid DESC"
            ).fetchall()
        return [_capture_row(row) for row in rows]

    def add_episodes(self, run_id: str, episodes: list[dict[str, Any]]) -> int:
        with self._connect() as connection:
            run = connection.execute(
                "SELECT id FROM capture_runs WHERE id = ?", (run_id,)
            ).fetchone()
            if run is None:
                raise LookupError("capture run not found")
            for episode in episodes:
                connection.execute(
                    "INSERT OR IGNORE INTO episodes"
                    " (id, capture_run_id, task_id, digest, created_at, payload)"
                    " VALUES (?, ?, ?, ?, ?, ?)",
                    (
                        episode["id"],
                        run_id,
                        episode["task_id"],
                        episode["digest"],
                        episode["created_at"],
                        _json(episode),
                    ),
                )
            count = int(
                connection.execute(
                    "SELECT COUNT(*) FROM episodes WHERE capture_run_id = ?", (run_id,)
                ).fetchone()[0]
            )
            connection.execute(
                "UPDATE capture_runs SET episode_count = ?, updated_at = ? WHERE id = ?",
                (count, now(), run_id),
            )
        return count

    def fail_capture_run(
        self, run_id: str, error: str
    ) -> dict[str, Any] | None:
        with self._connect() as connection:
            cursor = connection.execute(
                "UPDATE capture_runs SET status = 'failed', error = ?, updated_at = ?"
                " WHERE id = ?",
                (error, now(), run_id),
            )
            if cursor.rowcount == 0:
                return None
        return self.get_capture_run(run_id)

    def delete_capture_run(self, run_id: str) -> bool:
        with self._connect() as connection:
            connection.execute(
                "DELETE FROM episodes WHERE capture_run_id = ?", (run_id,)
            )
            cursor = connection.execute(
                "DELETE FROM capture_runs WHERE id = ?", (run_id,)
            )
            return cursor.rowcount > 0

    def complete_capture_run(self, run_id: str) -> dict[str, Any] | None:
        with self._connect() as connection:
            cursor = connection.execute(
                "UPDATE capture_runs SET status = 'completed', updated_at = ?"
                " WHERE id = ?",
                (now(), run_id),
            )
            if cursor.rowcount == 0:
                return None
        return self.get_capture_run(run_id)

    def list_episodes(
        self,
        *,
        capture_run_id: str | None = None,
        limit: int = 100,
    ) -> list[dict[str, Any]]:
        where = " WHERE capture_run_id = ?" if capture_run_id else ""
        values: tuple[Any, ...] = (
            (capture_run_id, limit) if capture_run_id else (limit,)
        )
        with self._connect() as connection:
            rows = connection.execute(
                "SELECT payload, capture_run_id FROM episodes"
                f"{where} ORDER BY created_at DESC, rowid DESC LIMIT ?",
                values,
            ).fetchall()
        result: list[dict[str, Any]] = []
        for row in rows:
            payload = json.loads(row["payload"])
            payload.setdefault("capture_run_id", row["capture_run_id"])
            result.append(payload)
        return result

    def get_episodes_by_ids(self, episode_ids: list[str]) -> list[dict[str, Any]]:
        if not episode_ids:
            return []
        placeholders = ",".join("?" for _ in episode_ids)
        with self._connect() as connection:
            rows = connection.execute(
                f"SELECT payload FROM episodes WHERE id IN ({placeholders})",
                tuple(episode_ids),
            ).fetchall()
        return [json.loads(row["payload"]) for row in rows]

    def create_dataset(
        self,
        *,
        name: str,
        harness: str,
        episodes: list[dict[str, Any]],
        digest: str,
        path: Path,
        manifest: dict[str, Any],
    ) -> dict[str, Any]:
        dataset_id = uuid.uuid4().hex
        with self._connect() as connection:
            connection.execute(
                "INSERT INTO datasets"
                " (id, created_at, name, harness, status, episode_count, digest,"
                " path, manifest) VALUES (?, ?, ?, ?, 'ready', ?, ?, ?, ?)",
                (
                    dataset_id,
                    now(),
                    name,
                    harness,
                    len(episodes),
                    digest,
                    str(path),
                    _json(manifest),
                ),
            )
        return self.get_dataset(dataset_id)

    def get_dataset(self, dataset_id: str) -> dict[str, Any] | None:
        with self._connect() as connection:
            row = connection.execute(
                "SELECT * FROM datasets WHERE id = ?", (dataset_id,)
            ).fetchone()
        return _dataset_row(row) if row else None

    def list_datasets(self) -> list[dict[str, Any]]:
        with self._connect() as connection:
            rows = connection.execute(
                "SELECT * FROM datasets ORDER BY created_at DESC, rowid DESC"
            ).fetchall()
        return [_dataset_row(row) for row in rows]

    def create_training_job(
        self,
        *,
        dataset_id: str,
        harness: str,
        backend: str,
        algorithm: str,
        manifest: dict[str, Any],
    ) -> dict[str, Any]:
        job_id = uuid.uuid4().hex
        timestamp = now()
        with self._connect() as connection:
            connection.execute(
                "INSERT INTO training_jobs"
                " (id, created_at, updated_at, dataset_id, harness, backend,"
                " algorithm, status, external_id, manifest, metrics, artifacts,"
                " error) VALUES (?, ?, ?, ?, ?, ?, ?, 'queued', NULL, ?, '{}',"
                " '[]', NULL)",
                (
                    job_id,
                    timestamp,
                    timestamp,
                    dataset_id,
                    harness,
                    backend,
                    algorithm,
                    _json(manifest),
                ),
            )
        return self.get_training_job(job_id)

    def get_training_job(self, job_id: str) -> dict[str, Any] | None:
        with self._connect() as connection:
            row = connection.execute(
                "SELECT * FROM training_jobs WHERE id = ?", (job_id,)
            ).fetchone()
        return _job_row(row) if row else None

    def list_training_jobs(self) -> list[dict[str, Any]]:
        with self._connect() as connection:
            rows = connection.execute(
                "SELECT * FROM training_jobs ORDER BY created_at DESC, rowid DESC"
            ).fetchall()
        return [_job_row(row) for row in rows]

    def update_training_job(
        self,
        job_id: str,
        *,
        status: str | None = None,
        external_id: str | None = None,
        metrics: dict[str, Any] | None = None,
        artifacts: list[dict[str, Any]] | None = None,
        error: str | None = None,
    ) -> dict[str, Any] | None:
        updates: dict[str, Any] = {"updated_at": now()}
        if status is not None:
            updates["status"] = status
        if external_id is not None:
            updates["external_id"] = external_id
        if metrics is not None:
            updates["metrics"] = _json(metrics)
        if artifacts is not None:
            updates["artifacts"] = _json(artifacts)
        if error is not None:
            updates["error"] = error
        assignments = ", ".join(f"{key} = ?" for key in updates)
        with self._connect() as connection:
            cursor = connection.execute(
                f"UPDATE training_jobs SET {assignments} WHERE id = ?",
                (*updates.values(), job_id),
            )
            if cursor.rowcount == 0:
                return None
        return self.get_training_job(job_id)

    def create_evaluation(
        self,
        *,
        training_job_id: str,
        dataset_id: str,
        harness: str,
        name: str,
        baseline_model: str,
        candidate_model: str | None,
        manifest: dict[str, Any],
    ) -> dict[str, Any]:
        evaluation_id = uuid.uuid4().hex
        timestamp = now()
        with self._connect() as connection:
            connection.execute(
                "INSERT INTO evaluations"
                " (id, created_at, updated_at, training_job_id, dataset_id,"
                " harness, name, status, external_id, baseline_model,"
                " candidate_model, manifest, metrics, cases, artifacts,"
                " gates, release_status, release_label, error)"
                " VALUES (?, ?, ?, ?, ?, ?, ?, 'queued', NULL, ?, ?, ?,"
                " '{}', '[]', '[]', '{}', 'candidate', NULL, NULL)",
                (
                    evaluation_id,
                    timestamp,
                    timestamp,
                    training_job_id,
                    dataset_id,
                    harness,
                    name,
                    baseline_model,
                    candidate_model,
                    _json(manifest),
                ),
            )
        return self.get_evaluation(evaluation_id)

    def get_evaluation(self, evaluation_id: str) -> dict[str, Any] | None:
        with self._connect() as connection:
            row = connection.execute(
                "SELECT * FROM evaluations WHERE id = ?", (evaluation_id,)
            ).fetchone()
        return _evaluation_row(row) if row else None

    def list_evaluations(self) -> list[dict[str, Any]]:
        with self._connect() as connection:
            rows = connection.execute(
                "SELECT * FROM evaluations ORDER BY created_at DESC, rowid DESC"
            ).fetchall()
        return [_evaluation_row(row) for row in rows]

    def update_evaluation(
        self,
        evaluation_id: str,
        *,
        status: str | None = None,
        external_id: str | None = None,
        metrics: dict[str, Any] | None = None,
        cases: list[dict[str, Any]] | None = None,
        artifacts: list[dict[str, Any]] | None = None,
        gates: dict[str, Any] | None = None,
        error: str | None = None,
    ) -> dict[str, Any] | None:
        updates: dict[str, Any] = {"updated_at": now()}
        if status is not None:
            updates["status"] = status
        if external_id is not None:
            updates["external_id"] = external_id
        if metrics is not None:
            updates["metrics"] = _json(metrics)
        if cases is not None:
            updates["cases"] = _json(cases)
        if artifacts is not None:
            updates["artifacts"] = _json(artifacts)
        if gates is not None:
            updates["gates"] = _json(gates)
        if error is not None:
            updates["error"] = error
        assignments = ", ".join(f"{key} = ?" for key in updates)
        with self._connect() as connection:
            cursor = connection.execute(
                f"UPDATE evaluations SET {assignments} WHERE id = ?",
                (*updates.values(), evaluation_id),
            )
            if cursor.rowcount == 0:
                return None
        return self.get_evaluation(evaluation_id)

    def list_evaluations_for_training_job(
        self, training_job_id: str
    ) -> list[dict[str, Any]]:
        with self._connect() as connection:
            rows = connection.execute(
                "SELECT * FROM evaluations WHERE training_job_id = ?"
                " ORDER BY created_at DESC, rowid DESC",
                (training_job_id,),
            ).fetchall()
        return [_evaluation_row(row) for row in rows]

    def update_evaluation_release(
        self,
        evaluation_id: str,
        *,
        status: str,
        label: str | None,
    ) -> dict[str, Any] | None:
        with self._connect() as connection:
            cursor = connection.execute(
                "UPDATE evaluations SET release_status = ?, release_label = ?,"
                " updated_at = ? WHERE id = ?",
                (status, label, now(), evaluation_id),
            )
            if cursor.rowcount == 0:
                return None
        return self.get_evaluation(evaluation_id)

    def create_model_release(
        self,
        *,
        evaluation_id: str,
        label: str,
        registry: str,
        revision: str,
        digest: str,
        artifact_name: str,
        channel: str,
        manifest: dict[str, Any],
    ) -> dict[str, Any]:
        release_id = uuid.uuid4().hex
        with self._connect() as connection:
            connection.execute("UPDATE model_releases SET active = 0")
            connection.execute(
                "INSERT INTO model_releases"
                " (id, created_at, evaluation_id, label, registry, revision,"
                " digest, artifact_name, channel, manifest, active)"
                " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1)",
                (
                    release_id,
                    now(),
                    evaluation_id,
                    label,
                    registry,
                    revision,
                    digest,
                    artifact_name,
                    channel,
                    _json(manifest),
                ),
            )
        return self.get_model_release(label)

    def get_model_release(self, label: str) -> dict[str, Any] | None:
        with self._connect() as connection:
            row = connection.execute(
                "SELECT * FROM model_releases WHERE label = ?", (label,)
            ).fetchone()
        return _release_row(row) if row else None

    def list_model_releases(self) -> list[dict[str, Any]]:
        with self._connect() as connection:
            rows = connection.execute(
                "SELECT * FROM model_releases ORDER BY created_at DESC, rowid DESC"
            ).fetchall()
        return [_release_row(row) for row in rows]

    def activate_model_release(
        self, label: str, channel: str
    ) -> dict[str, Any] | None:
        with self._connect() as connection:
            release = connection.execute(
                "SELECT id FROM model_releases WHERE label = ?", (label,)
            ).fetchone()
            if release is None:
                return None
            connection.execute("UPDATE model_releases SET active = 0")
            connection.execute(
                "UPDATE model_releases SET channel = ?, active = 1 WHERE label = ?",
                (channel, label),
            )
        return self.get_model_release(label)


def _json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


def _capture_row(row: sqlite3.Row) -> dict[str, Any]:
    value = dict(row)
    value["config"] = json.loads(value["config"])
    value["manifest"] = json.loads(value["manifest"])
    return value


def _dataset_row(row: sqlite3.Row) -> dict[str, Any]:
    value = dict(row)
    value["manifest"] = json.loads(value["manifest"])
    return value


def _job_row(row: sqlite3.Row) -> dict[str, Any]:
    value = dict(row)
    value["manifest"] = json.loads(value["manifest"])
    value["metrics"] = json.loads(value["metrics"])
    value["artifacts"] = json.loads(value["artifacts"])
    return value


def _evaluation_row(row: sqlite3.Row) -> dict[str, Any]:
    value = dict(row)
    value["manifest"] = json.loads(value["manifest"])
    value["metrics"] = json.loads(value["metrics"])
    value["cases"] = json.loads(value["cases"])
    value["artifacts"] = json.loads(value["artifacts"])
    value["gates"] = json.loads(value.get("gates") or "{}")
    return value


def _release_row(row: sqlite3.Row) -> dict[str, Any]:
    value = dict(row)
    value["active"] = bool(value["active"])
    value["manifest"] = json.loads(value["manifest"])
    return value


def _ensure_column(
    connection: sqlite3.Connection,
    *,
    table: str,
    column: str,
    declaration: str,
) -> None:
    columns = {
        row["name"]
        for row in connection.execute(f"PRAGMA table_info({table})").fetchall()
    }
    if column not in columns:
        connection.execute(
            f"ALTER TABLE {table} ADD COLUMN {column} {declaration}"
        )
