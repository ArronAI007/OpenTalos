"""Local knowledge index built from project files and task attachments."""

from __future__ import annotations

import datetime
import re
import sqlite3
import uuid
from pathlib import Path
from typing import Any

from storage.sqlite import connect

CHUNK_SIZE = 600
CHUNK_OVERLAP = 80

_SCHEMA = """
CREATE TABLE IF NOT EXISTS knowledge_chunks (
  id TEXT PRIMARY KEY,
  source_type TEXT NOT NULL,
  source_id TEXT NOT NULL,
  name TEXT NOT NULL,
  content TEXT NOT NULL,
  chunk_index INTEGER NOT NULL,
  project_id TEXT,
  task_id TEXT,
  created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_knowledge_source ON knowledge_chunks(source_type, source_id);
CREATE INDEX IF NOT EXISTS idx_knowledge_project ON knowledge_chunks(project_id);
CREATE INDEX IF NOT EXISTS idx_knowledge_task ON knowledge_chunks(task_id);
"""

_ASCII_TOKEN = re.compile(r"[a-z0-9_]+")


def _now() -> str:
    return datetime.datetime.now().strftime("%Y-%m-%dT%H:%M:%S.%f")


def chunk_text(text: str, *, size: int = CHUNK_SIZE, overlap: int = CHUNK_OVERLAP) -> list[str]:
    clean = text.strip()
    if not clean:
        return []
    if len(clean) <= size:
        return [clean]
    chunks: list[str] = []
    start = 0
    step = max(1, size - overlap)
    while start < len(clean):
        piece = clean[start : start + size].strip()
        if piece:
            chunks.append(piece)
        if start + size >= len(clean):
            break
        start += step
    return chunks


def tokenize(text: str) -> set[str]:
    lower = text.lower()
    tokens = set(_ASCII_TOKEN.findall(lower))
    cjk = [ch for ch in lower if "\u4e00" <= ch <= "\u9fff"]
    tokens.update(cjk)
    tokens.update(cjk[i] + cjk[i + 1] for i in range(len(cjk) - 1))
    return tokens


class KnowledgeIndex:
    def __init__(self, path: Path, *, task_attachments, project_files) -> None:
        self.path = Path(path)
        self.task_attachments = task_attachments
        self.project_files = project_files
        with self._connect() as connection:
            connection.executescript(_SCHEMA)

    def _connect(self) -> sqlite3.Connection:
        return connect(self.path)

    def add_source(
        self,
        source_type: str,
        source_id: str,
        *,
        name: str,
        content: str,
        project_id: str | None = None,
        task_id: str | None = None,
    ) -> int:
        chunks = chunk_text(content)
        with self._connect() as connection:
            connection.execute(
                "DELETE FROM knowledge_chunks WHERE source_type = ? AND source_id = ?",
                (source_type, source_id),
            )
            now = _now()
            for index, chunk in enumerate(chunks):
                connection.execute(
                    "INSERT INTO knowledge_chunks"
                    " (id, source_type, source_id, name, content, chunk_index, project_id, task_id, created_at)"
                    " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (uuid.uuid4().hex, source_type, source_id, name, chunk, index, project_id, task_id, now),
                )
        return len(chunks)

    def remove_source(self, source_type: str, source_id: str) -> None:
        with self._connect() as connection:
            connection.execute(
                "DELETE FROM knowledge_chunks WHERE source_type = ? AND source_id = ?",
                (source_type, source_id),
            )

    def remove_task_sources(self, task_id: str) -> None:
        with self._connect() as connection:
            connection.execute(
                "DELETE FROM knowledge_chunks WHERE source_type = 'task_attachment' AND task_id = ?",
                (task_id,),
            )

    def sync_all(self) -> int:
        with self._connect() as connection:
            connection.execute("DELETE FROM knowledge_chunks")
        count = 0
        for attachment in self.task_attachments.list_all():
            count += self.add_source(
                "task_attachment",
                attachment["id"],
                name=attachment["name"],
                content=attachment["content"],
                task_id=attachment["task_id"],
            )
        for project_file in self.project_files.list_all():
            count += self.add_source(
                "project_file",
                project_file["id"],
                name=project_file["name"],
                content=project_file["content"],
                project_id=project_file["project_id"],
            )
        return count

    def sources(self) -> list[dict[str, Any]]:
        with self._connect() as connection:
            rows = connection.execute(
                "SELECT source_type, source_id, name, project_id, task_id,"
                " COUNT(*) AS chunk_count, MAX(created_at) AS indexed_at"
                " FROM knowledge_chunks"
                " GROUP BY source_type, source_id, name, project_id, task_id"
                " ORDER BY indexed_at DESC"
            ).fetchall()
        return [dict(row) for row in rows]

    def stats(self) -> dict[str, int]:
        with self._connect() as connection:
            row = connection.execute(
                "SELECT COUNT(*) AS total_chunks,"
                " COUNT(DISTINCT source_type || ':' || source_id) AS total_sources"
                " FROM knowledge_chunks"
            ).fetchone()
        return {"total_chunks": row["total_chunks"], "total_sources": row["total_sources"]}

    def rebuild(self) -> dict[str, Any]:
        indexed_chunks = self.sync_all()
        return {
            "indexed_chunks": indexed_chunks,
            **self.stats(),
            "sources": self.sources(),
        }

    def search(
        self,
        query: str,
        *,
        project_id: str | None = None,
        task_id: str | None = None,
        limit: int = 5,
    ) -> list[dict[str, Any]]:
        query_tokens = tokenize(query)
        if not query_tokens:
            return []
        with self._connect() as connection:
            rows = [dict(row) for row in connection.execute("SELECT * FROM knowledge_chunks").fetchall()]
            task_project = None
            if task_id is not None:
                task = connection.execute(
                    "SELECT project_id FROM tasks WHERE id = ?", (task_id,)
                ).fetchone()
                if task is None:
                    return []
                task_project = task["project_id"]

        scored: list[tuple[float, dict[str, Any]]] = []
        for row in rows:
            if task_id is not None:
                allowed = (
                    (row["source_type"] == "task_attachment" and row["task_id"] == task_id)
                    or (
                        task_project is not None
                        and row["source_type"] == "project_file"
                        and row["project_id"] == task_project
                    )
                )
            elif project_id is not None:
                allowed = row["source_type"] == "project_file" and row["project_id"] == project_id
            else:
                allowed = True
            if not allowed:
                continue
            row_tokens = tokenize(row["content"])
            overlap = len(query_tokens & row_tokens)
            if overlap == 0:
                continue
            title_hit = bool(query_tokens & tokenize(row["name"]))
            score = overlap / len(query_tokens) + (0.15 if title_hit else 0.0)
            scored.append((score, row))

        scored.sort(key=lambda item: (-item[0], item[1]["chunk_index"]))
        results: list[dict[str, Any]] = []
        seen_sources: set[tuple[str, str]] = set()
        for score, row in scored:
            key = (row["source_type"], row["source_id"])
            if key in seen_sources:
                continue
            seen_sources.add(key)
            results.append(
                {
                    "id": row["id"],
                    "source_type": row["source_type"],
                    "source_id": row["source_id"],
                    "name": row["name"],
                    "content": row["content"],
                    "chunk_index": row["chunk_index"],
                    "project_id": row["project_id"],
                    "task_id": row["task_id"],
                    "score": round(score, 4),
                }
            )
            if len(results) >= limit:
                break
        return results
