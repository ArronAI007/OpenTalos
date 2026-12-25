"""Local knowledge index built from project files and task attachments.

Retrieval is lexical (Chinese character/bigram + ASCII token overlap) by default and
becomes hybrid (lexical + embedding cosine similarity) when an embedding model is
configured in the model control plane or via EMBED_* environment variables.
"""

from __future__ import annotations

import datetime
import json
import re
import sqlite3
import uuid
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Any

from storage.sqlite import connect

CHUNK_SIZE = 600
CHUNK_OVERLAP = 80
SEMANTIC_MIN_SCORE = 0.25
LEXICAL_WEIGHT = 0.55
SEMANTIC_WEIGHT = 0.45
TITLE_BONUS = 0.12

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
  created_at TEXT NOT NULL,
  embedding TEXT
);
CREATE INDEX IF NOT EXISTS idx_knowledge_source ON knowledge_chunks(source_type, source_id);
CREATE INDEX IF NOT EXISTS idx_knowledge_project ON knowledge_chunks(project_id);
CREATE INDEX IF NOT EXISTS idx_knowledge_task ON knowledge_chunks(task_id);
"""

_ASCII_TOKEN = re.compile(r"[a-z0-9_]+")

Embedder = Callable[[str], Awaitable[list[float]]]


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


def _cosine_similarity(a: list[float], b: list[float]) -> float:
    dot = sum(x * y for x, y in zip(a, b))
    norm_a = sum(x * x for x in a) ** 0.5
    norm_b = sum(y * y for y in b) ** 0.5
    if norm_a == 0 or norm_b == 0:
        return 0.0
    return dot / (norm_a * norm_b)


def _lexical_score(query_tokens: set[str], row: dict[str, Any]) -> tuple[float, bool]:
    overlap = len(query_tokens & tokenize(row["content"]))
    title_hit = bool(query_tokens & tokenize(row["name"]))
    score = overlap / len(query_tokens) if query_tokens else 0.0
    return score, title_hit


def _dedupe_results(scored: list[tuple[float, dict[str, Any]]], limit: int) -> list[dict[str, Any]]:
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


class KnowledgeIndex:
    def __init__(
        self,
        path: Path,
        *,
        task_attachments,
        project_files,
        embedder: Embedder | None = None,
    ) -> None:
        self.path = Path(path)
        self.task_attachments = task_attachments
        self.project_files = project_files
        self._embedder = embedder
        with self._connect() as connection:
            connection.executescript(_SCHEMA)
            columns = {
                row["name"]
                for row in connection.execute("PRAGMA table_info(knowledge_chunks)").fetchall()
            }
            if "embedding" not in columns:
                connection.execute("ALTER TABLE knowledge_chunks ADD COLUMN embedding TEXT")

    def _connect(self) -> sqlite3.Connection:
        return connect(self.path)

    def _replace_chunks(
        self,
        source_type: str,
        source_id: str,
        *,
        name: str,
        chunks: list[str],
        project_id: str | None,
        task_id: str | None,
        embeddings: list[list[float] | None] | None = None,
    ) -> int:
        with self._connect() as connection:
            connection.execute(
                "DELETE FROM knowledge_chunks WHERE source_type = ? AND source_id = ?",
                (source_type, source_id),
            )
            now = _now()
            for index, chunk in enumerate(chunks):
                vector = embeddings[index] if embeddings and index < len(embeddings) else None
                connection.execute(
                    "INSERT INTO knowledge_chunks"
                    " (id, source_type, source_id, name, content, chunk_index, project_id, task_id, created_at, embedding)"
                    " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (
                        uuid.uuid4().hex,
                        source_type,
                        source_id,
                        name,
                        chunk,
                        index,
                        project_id,
                        task_id,
                        now,
                        json.dumps(vector) if vector is not None else None,
                    ),
                )
        return len(chunks)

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
        return self._replace_chunks(
            source_type,
            source_id,
            name=name,
            chunks=chunks,
            project_id=project_id,
            task_id=task_id,
        )

    async def _try_embed(self, text: str) -> list[float] | None:
        if self._embedder is None:
            return None
        try:
            return await self._embedder(text)
        except Exception:  # noqa: BLE001 - embedding 不可用/网络失败时降级为关键词检索
            return None

    async def _embed_chunks(self, chunks: list[str]) -> list[list[float] | None]:
        embeddings: list[list[float] | None] = []
        for chunk in chunks:
            vector = await self._try_embed(chunk)
            if vector is None:
                embeddings.extend([None] * (len(chunks) - len(embeddings)))
                break
            embeddings.append(vector)
        return embeddings

    async def index_source(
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
        embeddings = await self._embed_chunks(chunks)
        return self._replace_chunks(
            source_type,
            source_id,
            name=name,
            chunks=chunks,
            project_id=project_id,
            task_id=task_id,
            embeddings=embeddings,
        )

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

    async def rebuild_async(self) -> dict[str, Any]:
        self.sync_all()
        await self._embed_missing()
        return {
            "indexed_chunks": self.stats()["total_chunks"],
            **self.stats(),
            "sources": self.sources(),
        }

    async def _embed_missing(self) -> None:
        if self._embedder is None:
            return
        with self._connect() as connection:
            rows = connection.execute(
                "SELECT id, content FROM knowledge_chunks WHERE embedding IS NULL"
            ).fetchall()
        for row in rows:
            vector = await self._try_embed(row["content"])
            if vector is None:
                # embedding 配置/服务不可用时整批停止，避免为每个片段重复等待超时。
                return
            with self._connect() as connection:
                connection.execute(
                    "UPDATE knowledge_chunks SET embedding = ? WHERE id = ?",
                    (json.dumps(vector), row["id"]),
                )

    def _save_embedding(self, chunk_id: str, vector: list[float]) -> None:
        with self._connect() as connection:
            connection.execute(
                "UPDATE knowledge_chunks SET embedding = ? WHERE id = ?",
                (json.dumps(vector), chunk_id),
            )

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

    def _scoped_rows(
        self, project_id: str | None, task_id: str | None
    ) -> list[dict[str, Any]] | None:
        with self._connect() as connection:
            rows = [
                dict(row)
                for row in connection.execute("SELECT * FROM knowledge_chunks").fetchall()
            ]
            task_project = None
            if task_id is not None:
                task = connection.execute(
                    "SELECT project_id FROM tasks WHERE id = ?", (task_id,)
                ).fetchone()
                if task is None:
                    return None
                task_project = task["project_id"]

        eligible: list[dict[str, Any]] = []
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
            if allowed:
                eligible.append(row)
        return eligible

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
        rows = self._scoped_rows(project_id, task_id)
        if rows is None:
            return []
        scored: list[tuple[float, dict[str, Any]]] = []
        for row in rows:
            lexical, title_hit = _lexical_score(query_tokens, row)
            if lexical == 0:
                continue
            score = lexical + (TITLE_BONUS if title_hit else 0.0)
            scored.append((score, row))
        return _dedupe_results(scored, limit)

    async def search_async(
        self,
        query: str,
        *,
        project_id: str | None = None,
        task_id: str | None = None,
        limit: int = 5,
    ) -> tuple[list[dict[str, Any]], str]:
        query_tokens = tokenize(query)
        if not query_tokens:
            return [], "lexical"
        rows = self._scoped_rows(project_id, task_id)
        if rows is None:
            return [], "lexical"
        query_vector = await self._try_embed(query)
        if query_vector is None:
            return self.search(query, project_id=project_id, task_id=task_id, limit=limit), "lexical"

        scored: list[tuple[float, dict[str, Any]]] = []
        for row in rows:
            lexical, title_hit = _lexical_score(query_tokens, row)
            vector: list[float] | None = None
            if row.get("embedding"):
                try:
                    vector = json.loads(row["embedding"])
                except (TypeError, ValueError):
                    vector = None
            if vector is None:
                vector = await self._try_embed(row["content"])
                if vector is not None:
                    self._save_embedding(row["id"], vector)
            semantic = _cosine_similarity(query_vector, vector) if vector else 0.0
            if lexical == 0 and semantic < SEMANTIC_MIN_SCORE:
                continue
            score = (
                lexical * LEXICAL_WEIGHT
                + max(0.0, semantic) * SEMANTIC_WEIGHT
                + (TITLE_BONUS if title_hit else 0.0)
            )
            scored.append((score, row))
        return _dedupe_results(scored, limit), "hybrid"
