"""Per-task text attachment storage in the local SQLite database."""

from __future__ import annotations

import datetime
import sqlite3
import uuid
from pathlib import Path
from typing import Any

from storage.sqlite import connect

MAX_ATTACHMENT_BYTES = 512 * 1024
MAX_ATTACHMENTS_PER_TASK = 20

TEXT_EXTENSIONS = {
    "txt", "md", "markdown", "csv", "tsv", "json", "jsonl", "yaml", "yml",
    "xml", "html", "htm", "css", "js", "jsx", "mjs", "cjs", "ts", "tsx",
    "py", "go", "rs", "java", "c", "h", "cpp", "hpp", "sh", "bash", "zsh",
    "sql", "toml", "ini", "cfg", "conf", "log", "env",
}

_SCHEMA = """
CREATE TABLE IF NOT EXISTS task_attachments (
  id TEXT PRIMARY KEY,
  task_id TEXT NOT NULL REFERENCES tasks(id) ON DELETE CASCADE,
  name TEXT NOT NULL,
  mime_type TEXT NOT NULL,
  size INTEGER NOT NULL,
  content TEXT NOT NULL,
  created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_task_attachments_task
  ON task_attachments(task_id, created_at DESC);
"""


class AttachmentError(ValueError):
    """Invalid attachment input or limit exceeded."""


def _now() -> str:
    return datetime.datetime.now().strftime("%Y-%m-%dT%H:%M:%S.%f")


def is_supported_text_name(name: str) -> bool:
    lower = name.lower()
    if "." not in lower:
        return False
    extension = lower.rsplit(".", 1)[1]
    return extension in TEXT_EXTENSIONS


def _metadata(row: sqlite3.Row) -> dict[str, Any]:
    return {
        "id": row["id"],
        "task_id": row["task_id"],
        "name": row["name"],
        "mime_type": row["mime_type"],
        "size": row["size"],
        "created_at": row["created_at"],
    }


class TaskAttachmentStore:
    def __init__(self, path: Path) -> None:
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self._connect() as connection:
            connection.executescript(_SCHEMA)

    def _connect(self) -> sqlite3.Connection:
        return connect(self.path)

    def add(
        self,
        task_id: str,
        *,
        name: str,
        mime_type: str,
        content: str,
        size: int,
    ) -> dict[str, Any]:
        clean_name = Path(name).name.strip()
        if not clean_name or len(clean_name) > 200:
            raise AttachmentError("attachment name must be 1-200 characters")
        if size > MAX_ATTACHMENT_BYTES:
            raise AttachmentError("attachment too large")
        if not is_supported_text_name(clean_name):
            raise AttachmentError("unsupported attachment type")
        attachment_id = uuid.uuid4().hex
        now = _now()
        with self._connect() as connection:
            count = connection.execute(
                "SELECT COUNT(*) AS n FROM task_attachments WHERE task_id = ?",
                (task_id,),
            ).fetchone()["n"]
            if count >= MAX_ATTACHMENTS_PER_TASK:
                raise AttachmentError("too many attachments for this task")
            connection.execute(
                "INSERT INTO task_attachments"
                " (id, task_id, name, mime_type, size, content, created_at)"
                " VALUES (?, ?, ?, ?, ?, ?, ?)",
                (attachment_id, task_id, clean_name, mime_type or "text/plain", size, content, now),
            )
            row = connection.execute(
                "SELECT * FROM task_attachments WHERE id = ?", (attachment_id,)
            ).fetchone()
        return _metadata(row)

    def list(self, task_id: str) -> list[dict[str, Any]]:
        with self._connect() as connection:
            rows = connection.execute(
                "SELECT * FROM task_attachments WHERE task_id = ?"
                " ORDER BY created_at DESC, rowid DESC",
                (task_id,),
            ).fetchall()
        return [_metadata(row) for row in rows]

    def list_all(self) -> list[dict[str, Any]]:
        with self._connect() as connection:
            rows = connection.execute("SELECT * FROM task_attachments").fetchall()
        return [{**_metadata(row), "content": row["content"]} for row in rows]

    def get(self, task_id: str, attachment_id: str) -> dict[str, Any] | None:
        with self._connect() as connection:
            row = connection.execute(
                "SELECT * FROM task_attachments WHERE id = ? AND task_id = ?",
                (attachment_id, task_id),
            ).fetchone()
        if row is None:
            return None
        return {**_metadata(row), "content": row["content"]}

    def delete(self, task_id: str, attachment_id: str) -> bool:
        with self._connect() as connection:
            cursor = connection.execute(
                "DELETE FROM task_attachments WHERE id = ? AND task_id = ?",
                (attachment_id, task_id),
            )
            return cursor.rowcount > 0

_PROJECT_SCHEMA = """
CREATE TABLE IF NOT EXISTS project_files (
  id TEXT PRIMARY KEY,
  project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
  name TEXT NOT NULL,
  mime_type TEXT NOT NULL,
  size INTEGER NOT NULL,
  content TEXT NOT NULL,
  created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_project_files_project
  ON project_files(project_id, created_at DESC);
"""

MAX_PROJECT_FILES = 50


class ProjectFileStore:
    def __init__(self, path: Path) -> None:
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self._connect() as connection:
            connection.executescript(_PROJECT_SCHEMA)

    def _connect(self) -> sqlite3.Connection:
        return connect(self.path)

    def add(
        self,
        project_id: str,
        *,
        name: str,
        mime_type: str,
        content: str,
        size: int,
    ) -> dict[str, Any]:
        clean_name = Path(name).name.strip()
        if not clean_name or len(clean_name) > 200:
            raise AttachmentError("file name must be 1-200 characters")
        if size > MAX_ATTACHMENT_BYTES:
            raise AttachmentError("file too large")
        if not is_supported_text_name(clean_name):
            raise AttachmentError("unsupported file type")
        file_id = uuid.uuid4().hex
        now = _now()
        with self._connect() as connection:
            count = connection.execute(
                "SELECT COUNT(*) AS n FROM project_files WHERE project_id = ?",
                (project_id,),
            ).fetchone()["n"]
            if count >= MAX_PROJECT_FILES:
                raise AttachmentError("too many files for this project")
            connection.execute(
                "INSERT INTO project_files"
                " (id, project_id, name, mime_type, size, content, created_at)"
                " VALUES (?, ?, ?, ?, ?, ?, ?)",
                (file_id, project_id, clean_name, mime_type or "text/plain", size, content, now),
            )
            row = connection.execute(
                "SELECT * FROM project_files WHERE id = ?", (file_id,)
            ).fetchone()
        return _project_metadata(row)

    def list(self, project_id: str) -> list[dict[str, Any]]:
        with self._connect() as connection:
            rows = connection.execute(
                "SELECT * FROM project_files WHERE project_id = ?"
                " ORDER BY created_at DESC, rowid DESC",
                (project_id,),
            ).fetchall()
        return [_project_metadata(row) for row in rows]

    def list_all(self) -> list[dict[str, Any]]:
        with self._connect() as connection:
            rows = connection.execute("SELECT * FROM project_files").fetchall()
        return [{**_project_metadata(row), "content": row["content"]} for row in rows]

    def get(self, project_id: str, file_id: str) -> dict[str, Any] | None:
        with self._connect() as connection:
            row = connection.execute(
                "SELECT * FROM project_files WHERE id = ? AND project_id = ?",
                (file_id, project_id),
            ).fetchone()
        if row is None:
            return None
        return {**_project_metadata(row), "content": row["content"]}

    def delete(self, project_id: str, file_id: str) -> bool:
        with self._connect() as connection:
            cursor = connection.execute(
                "DELETE FROM project_files WHERE id = ? AND project_id = ?",
                (file_id, project_id),
            )
            return cursor.rowcount > 0


def _project_metadata(row: sqlite3.Row) -> dict[str, Any]:
    return {
        "id": row["id"],
        "project_id": row["project_id"],
        "name": row["name"],
        "mime_type": row["mime_type"],
        "size": row["size"],
        "created_at": row["created_at"],
    }

