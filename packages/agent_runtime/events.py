"""Append-only Session events with a monotonic per-session sequence."""

from __future__ import annotations

import datetime
import json
import sqlite3
import uuid
from pathlib import Path
from typing import Any

from storage.sqlite import connect

EVENT_TYPES = frozenset(
    {
        "session.started",
        "session.status_changed",
        "session.completed",
        "session.failed",
        "session.cancelled",
        "session.recovered",
        "turn.started",
        "turn.completed",
        "agent.started",
        "agent.finished",
        "tool.started",
        "tool.finished",
        "tool.denied",
        "approval.requested",
        "approval.resolved",
        "usage.updated",
        "external.stdout",
        "external.stderr",
        "external.exited",
    }
)


def _now() -> str:
    return datetime.datetime.now(datetime.timezone.utc).isoformat()


class SessionEventStore:
    def __init__(self, path: Path | str) -> None:
        self.path = Path(path)

    def _connect(self) -> sqlite3.Connection:
        return connect(self.path)

    def append(
        self,
        session_id: str,
        event_type: str,
        payload: dict[str, Any] | None = None,
        *,
        turn_id: str | None = None,
        agent_run_id: str | None = None,
        request_id: str | None = None,
    ) -> dict[str, Any]:
        if not session_id:
            raise ValueError("session_id is required")
        if not event_type:
            raise ValueError("event_type is required")
        event_id = uuid.uuid4().hex
        created_at = _now()
        body = json.dumps(payload or {}, ensure_ascii=False, separators=(",", ":"))
        connection = self._connect()
        try:
            connection.execute("BEGIN IMMEDIATE")
            row = connection.execute(
                "SELECT COALESCE(MAX(sequence), 0) + 1 FROM session_events"
                " WHERE session_id = ?",
                (session_id,),
            ).fetchone()
            sequence = int(row[0])
            connection.execute(
                "INSERT INTO session_events"
                " (id, session_id, sequence, turn_id, agent_run_id, request_id,"
                " type, payload, created_at)"
                " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    event_id,
                    session_id,
                    sequence,
                    turn_id,
                    agent_run_id,
                    request_id,
                    event_type,
                    body,
                    created_at,
                ),
            )
            connection.commit()
        except Exception:
            connection.rollback()
            raise
        finally:
            connection.close()
        return {
            "id": event_id,
            "session_id": session_id,
            "sequence": sequence,
            "turn_id": turn_id,
            "agent_run_id": agent_run_id,
            "request_id": request_id,
            "type": event_type,
            "payload": payload or {},
            "created_at": created_at,
        }

    def list_after(
        self,
        session_id: str,
        after: int = 0,
        limit: int = 200,
    ) -> list[dict[str, Any]]:
        if after < 0:
            raise ValueError("after must be >= 0")
        if not 1 <= limit <= 1000:
            raise ValueError("limit must be between 1 and 1000")
        connection = self._connect()
        try:
            rows = connection.execute(
                "SELECT * FROM session_events"
                " WHERE session_id = ? AND sequence > ?"
                " ORDER BY sequence ASC LIMIT ?",
                (session_id, after, limit),
            ).fetchall()
        finally:
            connection.close()
        return [_event_row(row) for row in rows]

    def recent_completed_sessions(self, since: str, limit: int = 100) -> list[dict[str, Any]]:
        connection = self._connect()
        try:
            rows = connection.execute(
                "SELECT session_id, MAX(created_at) AS created_at FROM session_events"
                " WHERE type = 'session.completed' AND created_at >= ?"
                " GROUP BY session_id ORDER BY created_at DESC LIMIT ?",
                (since, max(1, min(limit, 500))),
            ).fetchall()
        finally:
            connection.close()
        return [dict(row) for row in rows]

    def latest_sequence(self, session_id: str) -> int:
        connection = self._connect()
        try:
            row = connection.execute(
                "SELECT COALESCE(MAX(sequence), 0) FROM session_events"
                " WHERE session_id = ?",
                (session_id,),
            ).fetchone()
        finally:
            connection.close()
        return int(row[0])


def _event_row(row: sqlite3.Row) -> dict[str, Any]:
    value = dict(row)
    try:
        value["payload"] = json.loads(value["payload"])
    except (TypeError, json.JSONDecodeError):
        value["payload"] = {}
    return value
