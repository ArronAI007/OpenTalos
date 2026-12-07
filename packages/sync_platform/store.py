"""Persistence for sync credentials, runs, and per-provider state.

Secrets live in their own table so they never enter app settings, exports or
logs (015 FR-035). The database file is chmod 0600 because it already holds
provider API keys elsewhere.
"""

from __future__ import annotations

import datetime
import sqlite3
from pathlib import Path
from typing import Any

from storage.sqlite import connect

CREDENTIAL_NAMES = (
    "sync_webdav_password",
    "sync_s3_access_key",
    "sync_s3_secret_key",
    "sync_github_token",
    "sync_passphrase",
)

_CREDENTIAL_SCHEMA = """
CREATE TABLE IF NOT EXISTS sync_credentials (
  name TEXT PRIMARY KEY,
  value TEXT NOT NULL,
  updated_at TEXT NOT NULL
);
"""

_SYNC_SCHEMA = """
CREATE TABLE IF NOT EXISTS sync_runs (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  provider TEXT NOT NULL,
  direction TEXT NOT NULL,
  status TEXT NOT NULL,
  version TEXT,
  sha256 TEXT,
  bytes INTEGER NOT NULL DEFAULT 0,
  attempts INTEGER NOT NULL DEFAULT 1,
  error TEXT,
  started_at TEXT NOT NULL,
  finished_at TEXT
);
CREATE INDEX IF NOT EXISTS idx_sync_runs_started ON sync_runs(started_at DESC);
CREATE TABLE IF NOT EXISTS sync_state (
  provider TEXT PRIMARY KEY,
  last_version TEXT,
  last_sha256 TEXT,
  last_sync_at TEXT,
  last_direction TEXT
);
"""


def _now() -> str:
    return datetime.datetime.now(datetime.UTC).replace(microsecond=0).isoformat()


class SyncCredentialStore:
    """Named secrets used by the sync clients; values never leave this class."""

    def __init__(self, path: Path | str) -> None:
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self._connect() as connection:
            connection.executescript(_CREDENTIAL_SCHEMA)
        try:
            self.path.chmod(0o600)
        except OSError:
            pass

    def _connect(self) -> sqlite3.Connection:
        return connect(self.path)

    def set(self, name: str, value: str) -> None:
        if name not in CREDENTIAL_NAMES:
            raise ValueError(f"unknown credential {name}")
        with self._connect() as connection:
            if not value:
                connection.execute("DELETE FROM sync_credentials WHERE name = ?", (name,))
                return
            connection.execute(
                "INSERT INTO sync_credentials (name, value, updated_at) VALUES (?, ?, ?)"
                " ON CONFLICT(name) DO UPDATE SET value = excluded.value,"
                " updated_at = excluded.updated_at",
                (name, value, _now()),
            )

    def get(self, name: str) -> str | None:
        if name not in CREDENTIAL_NAMES:
            raise ValueError(f"unknown credential {name}")
        with self._connect() as connection:
            row = connection.execute(
                "SELECT value FROM sync_credentials WHERE name = ?", (name,)
            ).fetchone()
        return None if row is None else str(row["value"])

    def presence(self) -> dict[str, bool]:
        with self._connect() as connection:
            rows = connection.execute("SELECT name FROM sync_credentials").fetchall()
        present = {str(row["name"]) for row in rows}
        return {name: name in present for name in CREDENTIAL_NAMES}


class SyncStore:
    """Run history and last-known remote state per provider."""

    def __init__(self, path: Path | str) -> None:
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self._connect() as connection:
            connection.executescript(_SYNC_SCHEMA)

    def _connect(self) -> sqlite3.Connection:
        return connect(self.path)

    def start_run(
        self, provider: str, direction: str, *, version: str | None = None
    ) -> int:
        if direction not in {"upload", "download"}:
            raise ValueError("direction must be upload or download")
        with self._connect() as connection:
            cursor = connection.execute(
                "INSERT INTO sync_runs (provider, direction, status, version, started_at)"
                " VALUES (?, ?, 'running', ?, ?)",
                (provider, direction, version, _now()),
            )
            return int(cursor.lastrowid)

    def finish_run(
        self,
        run_id: int,
        *,
        status: str,
        sha256: str | None = None,
        bytes_written: int = 0,
        attempts: int = 1,
        error: str | None = None,
    ) -> None:
        if status not in {"ok", "failed", "conflict"}:
            raise ValueError("invalid status")
        with self._connect() as connection:
            connection.execute(
                "UPDATE sync_runs SET status = ?, sha256 = ?, bytes = ?, attempts = ?,"
                " error = ?, finished_at = ? WHERE id = ?",
                (
                    status,
                    sha256,
                    bytes_written,
                    attempts,
                    None if error is None else error[:500],
                    _now(),
                    run_id,
                ),
            )

    def recent_runs(self, limit: int = 20) -> list[dict[str, Any]]:
        with self._connect() as connection:
            rows = connection.execute(
                "SELECT * FROM sync_runs ORDER BY id DESC LIMIT ?", (max(1, limit),)
            ).fetchall()
        return [dict(row) for row in rows]

    def get_state(self, provider: str) -> dict[str, Any] | None:
        with self._connect() as connection:
            row = connection.execute(
                "SELECT * FROM sync_state WHERE provider = ?", (provider,)
            ).fetchone()
        return None if row is None else dict(row)

    def set_state(
        self,
        provider: str,
        *,
        last_version: str | None,
        last_sha256: str | None,
        last_direction: str,
    ) -> None:
        with self._connect() as connection:
            connection.execute(
                "INSERT INTO sync_state (provider, last_version, last_sha256, last_sync_at,"
                " last_direction) VALUES (?, ?, ?, ?, ?)"
                " ON CONFLICT(provider) DO UPDATE SET last_version = excluded.last_version,"
                " last_sha256 = excluded.last_sha256, last_sync_at = excluded.last_sync_at,"
                " last_direction = excluded.last_direction",
                (provider, last_version, last_sha256, _now(), last_direction),
            )
