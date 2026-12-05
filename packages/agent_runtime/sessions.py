"""Session, turn, and agent-run lifecycle projection."""

from __future__ import annotations

import datetime
import json
import sqlite3
import uuid
from pathlib import Path
from typing import Any

from agent_runtime.events import SessionEventStore
from agent_runtime.schema import ensure_schema
from storage.sqlite import connect

SESSION_STATUSES = frozenset(
    {
        "idle",
        "running",
        "waiting_approval",
        "tool_running",
        "completed",
        "failed",
        "cancelled",
    }
)
TERMINAL_STATUSES = frozenset({"completed", "failed", "cancelled"})
_RUN_STATUSES = frozenset({"starting", "running", "completed", "failed", "cancelled"})
_ALLOWED = {
    "idle": {"running", "failed", "cancelled"},
    "running": {
        "idle",
        "waiting_approval",
        "tool_running",
        "completed",
        "failed",
        "cancelled",
    },
    "waiting_approval": {"running", "failed", "cancelled"},
    "tool_running": {"running", "failed", "cancelled"},
    "completed": set(),
    "failed": set(),
    "cancelled": set(),
}


class SessionValidationError(ValueError):
    """Raised when a Session operation is not valid."""


class SessionNotFoundError(LookupError):
    """Raised when a Session does not exist."""


def _now() -> str:
    return datetime.datetime.now(datetime.timezone.utc).isoformat()


class SessionStore:
    def __init__(self, path: Path | str) -> None:
        self.path = Path(path)
        ensure_schema(self.path)
        self.events = SessionEventStore(self.path)

    def _connect(self) -> sqlite3.Connection:
        return connect(self.path)

    def create_session(
        self,
        task_id: str,
        *,
        agent_id: str | None = None,
        metadata: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        task_id = str(task_id or "").strip()
        if not task_id or len(task_id) > 128:
            raise SessionValidationError("task_id is required and must be <= 128 chars")
        session_id = uuid.uuid4().hex
        now = _now()
        connection = self._connect()
        try:
            connection.execute(
                "INSERT INTO agent_sessions"
                " (id, task_id, agent_id, status, created_at, updated_at, metadata)"
                " VALUES (?, ?, ?, 'idle', ?, ?, ?)",
                (
                    session_id,
                    task_id,
                    agent_id,
                    now,
                    now,
                    json.dumps(metadata, ensure_ascii=False) if metadata else None,
                ),
            )
            connection.commit()
        finally:
            connection.close()
        created = self.get_session(session_id)
        if created is None:
            raise RuntimeError("created session could not be read")
        return created

    def get_session(self, session_id: str) -> dict[str, Any] | None:
        connection = self._connect()
        try:
            row = connection.execute(
                "SELECT * FROM agent_sessions WHERE id = ?", (session_id,)
            ).fetchone()
        finally:
            connection.close()
        if row is None:
            return None
        value = dict(row)
        try:
            value["metadata"] = json.loads(value["metadata"]) if value["metadata"] else None
        except json.JSONDecodeError:
            value["metadata"] = None
        value["usage"] = self.usage_summary(session_id)
        return value

    def get_by_task(self, task_id: str) -> dict[str, Any] | None:
        connection = self._connect()
        try:
            row = connection.execute(
                "SELECT * FROM agent_sessions WHERE task_id = ?"
                " ORDER BY created_at DESC, rowid DESC LIMIT 1",
                (task_id,),
            ).fetchone()
        finally:
            connection.close()
        return self.get_session(row["id"]) if row else None

    def ensure_for_task(
        self,
        task_id: str,
        *,
        agent_id: str | None = None,
    ) -> dict[str, Any]:
        existing = self.get_by_task(task_id)
        if existing is not None and existing["status"] not in TERMINAL_STATUSES:
            return existing
        return self.create_session(task_id, agent_id=agent_id)

    def list_sessions(
        self,
        *,
        status: str | None = None,
        task_id: str | None = None,
        limit: int = 50,
    ) -> list[dict[str, Any]]:
        if status is not None and status not in SESSION_STATUSES:
            raise SessionValidationError(f"invalid status: {status}")
        if not 1 <= limit <= 200:
            raise SessionValidationError("limit must be between 1 and 200")
        clauses: list[str] = []
        values: list[Any] = []
        if status:
            clauses.append("status = ?")
            values.append(status)
        if task_id:
            clauses.append("task_id = ?")
            values.append(task_id)
        where = f" WHERE {' AND '.join(clauses)}" if clauses else ""
        values.append(limit)
        connection = self._connect()
        try:
            rows = connection.execute(
                "SELECT * FROM agent_sessions"
                f"{where} ORDER BY updated_at DESC, rowid DESC LIMIT ?",
                values,
            ).fetchall()
        finally:
            connection.close()
        return [self.get_session(row["id"]) for row in rows if row["id"]]

    def start_session(self, session_id: str) -> dict[str, Any]:
        return self.transition(session_id, "running")

    def transition(
        self,
        session_id: str,
        status: str,
        *,
        error: str | None = None,
    ) -> dict[str, Any]:
        if status not in SESSION_STATUSES:
            raise SessionValidationError(f"invalid status: {status}")
        current = self.get_session(session_id)
        if current is None:
            raise SessionNotFoundError(session_id)
        previous = current["status"]
        if previous == status:
            return current
        if status not in _ALLOWED.get(previous, set()):
            raise SessionValidationError(
                f"cannot transition session from {previous} to {status}"
            )
        now = _now()
        ended_at = now if status in TERMINAL_STATUSES else None
        connection = self._connect()
        try:
            connection.execute(
                "UPDATE agent_sessions SET status = ?, updated_at = ?,"
                " ended_at = COALESCE(?, ended_at), error = COALESCE(?, error)"
                " WHERE id = ?",
                (status, now, ended_at, error, session_id),
            )
            connection.commit()
        finally:
            connection.close()
        event_type = {
            "completed": "session.completed",
            "failed": "session.failed",
            "cancelled": "session.cancelled",
        }.get(status, "session.status_changed")
        if previous == "idle" and status == "running":
            event_type = "session.started"
        self.events.append(
            session_id,
            event_type,
            {"from": previous, "to": status, "error": error},
        )
        updated = self.get_session(session_id)
        if updated is None:
            raise RuntimeError("updated session could not be read")
        return updated

    def start_turn(self, session_id: str) -> dict[str, Any]:
        session = self.get_session(session_id)
        if session is None:
            raise SessionNotFoundError(session_id)
        if session["status"] == "idle":
            session = self.start_session(session_id)
        if session["status"] not in {"running", "waiting_approval", "tool_running"}:
            raise SessionValidationError(
                f"cannot start a turn while session is {session['status']}"
            )
        connection = self._connect()
        try:
            row = connection.execute(
                "SELECT COALESCE(MAX(ordinal), 0) + 1 FROM session_turns"
                " WHERE session_id = ?",
                (session_id,),
            ).fetchone()
            ordinal = int(row[0])
            turn_id = uuid.uuid4().hex
            now = _now()
            connection.execute(
                "INSERT INTO session_turns"
                " (id, session_id, ordinal, status, started_at)"
                " VALUES (?, ?, ?, 'running', ?)",
                (turn_id, session_id, ordinal, now),
            )
            connection.execute(
                "UPDATE agent_sessions SET current_turn_id = ?, updated_at = ?"
                " WHERE id = ?",
                (turn_id, now, session_id),
            )
            connection.commit()
        finally:
            connection.close()
        self.events.append(
            session_id, "turn.started", {"ordinal": ordinal}, turn_id=turn_id
        )
        return {
            "id": turn_id,
            "session_id": session_id,
            "ordinal": ordinal,
            "status": "running",
            "started_at": now,
        }

    def finish_turn(
        self,
        session_id: str,
        turn_id: str,
        *,
        status: str = "completed",
        error: str | None = None,
    ) -> None:
        if status not in {"completed", "failed", "cancelled"}:
            raise SessionValidationError(f"invalid turn status: {status}")
        now = _now()
        connection = self._connect()
        try:
            cursor = connection.execute(
                "UPDATE session_turns SET status = ?, ended_at = ?"
                " WHERE id = ? AND session_id = ?",
                (status, now, turn_id, session_id),
            )
            if cursor.rowcount == 0:
                raise SessionNotFoundError(turn_id)
            connection.commit()
        finally:
            connection.close()
        event_type = "turn.completed" if status == "completed" else f"turn.{status}"
        self.events.append(
            session_id,
            event_type,
            {"status": status, "error": error},
            turn_id=turn_id,
        )

    def cancel_session(self, session_id: str) -> dict[str, Any]:
        session = self.get_session(session_id)
        if session is None:
            raise SessionNotFoundError(session_id)
        if session["status"] in TERMINAL_STATUSES:
            raise SessionValidationError(f"session is already {session['status']}")
        return self.transition(session_id, "cancelled")

    def create_agent_run(
        self,
        session_id: str,
        *,
        agent_id: str,
        kind: str = "builtin",
        turn_id: str | None = None,
        parent_run_id: str | None = None,
        metadata: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        if kind not in {"builtin", "external"}:
            raise SessionValidationError("kind must be builtin or external")
        if self.get_session(session_id) is None:
            raise SessionNotFoundError(session_id)
        run_id = uuid.uuid4().hex
        now = _now()
        connection = self._connect()
        try:
            connection.execute(
                "INSERT INTO agent_runs"
                " (id, session_id, turn_id, parent_run_id, agent_id, kind, status,"
                " started_at, metadata)"
                " VALUES (?, ?, ?, ?, ?, ?, 'starting', ?, ?)",
                (
                    run_id,
                    session_id,
                    turn_id,
                    parent_run_id,
                    agent_id,
                    kind,
                    now,
                    json.dumps(metadata, ensure_ascii=False) if metadata else None,
                ),
            )
            connection.commit()
        finally:
            connection.close()
        self.events.append(
            session_id,
            "agent.started",
            {"agent_id": agent_id, "kind": kind},
            turn_id=turn_id,
            agent_run_id=run_id,
        )
        return self.get_agent_run(run_id) or {}

    def get_agent_run(self, run_id: str) -> dict[str, Any] | None:
        connection = self._connect()
        try:
            row = connection.execute(
                "SELECT * FROM agent_runs WHERE id = ?", (run_id,)
            ).fetchone()
        finally:
            connection.close()
        return _agent_run_row(row) if row else None

    def finish_agent_run(
        self,
        run_id: str,
        *,
        status: str = "completed",
        exit_code: int | None = None,
        error: str | None = None,
    ) -> dict[str, Any]:
        if status not in _RUN_STATUSES - {"starting", "running"}:
            raise SessionValidationError(f"invalid agent run status: {status}")
        run = self.get_agent_run(run_id)
        if run is None:
            raise SessionNotFoundError(run_id)
        now = _now()
        connection = self._connect()
        try:
            connection.execute(
                "UPDATE agent_runs SET status = ?, ended_at = ?, exit_code = ?, error = ?"
                " WHERE id = ?",
                (status, now, exit_code, error, run_id),
            )
            connection.commit()
        finally:
            connection.close()
        self.events.append(
            run["session_id"],
            "agent.finished",
            {"status": status, "exit_code": exit_code, "error": error},
            turn_id=run.get("turn_id"),
            agent_run_id=run_id,
        )
        return self.get_agent_run(run_id) or {}

    def recover_stale(self) -> list[dict[str, Any]]:
        connection = self._connect()
        try:
            rows = connection.execute(
                "SELECT id FROM agent_sessions"
                " WHERE status IN ('running', 'waiting_approval', 'tool_running')"
            ).fetchall()
        finally:
            connection.close()
        recovered = []
        for row in rows:
            session = self.transition(
                row["id"], "failed", error="process restarted before completion"
            )
            self.events.append(
                row["id"],
                "session.recovered",
                {"to": "failed", "reason": "process_restarted"},
            )
            recovered.append(session)
        return recovered

    def record_usage(
        self,
        session_id: str,
        *,
        provider: str = "session",
        model: str = "",
        input_tokens: int = 0,
        output_tokens: int = 0,
        cached_tokens: int = 0,
        reasoning_tokens: int = 0,
        cost_usd: float = 0.0,
        cost_currency: str = "USD",
        requests: int = 1,
    ) -> None:
        total_tokens = int(input_tokens) + int(output_tokens)
        now = _now()
        connection = self._connect()
        try:
            connection.execute(
                "INSERT INTO session_usage"
                " (id, session_id, provider, model, input_tokens, output_tokens,"
                " cached_tokens, reasoning_tokens, total_tokens, cost_usd,"
                " cost_currency, requests, updated_at)"
                " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)"
                " ON CONFLICT(session_id, provider, model) DO UPDATE SET"
                " input_tokens = input_tokens + excluded.input_tokens,"
                " output_tokens = output_tokens + excluded.output_tokens,"
                " cached_tokens = cached_tokens + excluded.cached_tokens,"
                " reasoning_tokens = reasoning_tokens + excluded.reasoning_tokens,"
                " total_tokens = total_tokens + excluded.total_tokens,"
                " cost_usd = cost_usd + excluded.cost_usd,"
                " cost_currency = excluded.cost_currency,"
                " requests = requests + excluded.requests,"
                " updated_at = excluded.updated_at",
                (
                    uuid.uuid4().hex,
                    session_id,
                    provider,
                    model,
                    int(input_tokens),
                    int(output_tokens),
                    int(cached_tokens),
                    int(reasoning_tokens),
                    total_tokens,
                    float(cost_usd),
                    cost_currency,
                    int(requests),
                    now,
                ),
            )
            connection.commit()
        finally:
            connection.close()

    def prune_events(self, *, days: int = 30) -> int:
        if days < 1:
            raise SessionValidationError("days must be >= 1")
        cutoff = (
            datetime.datetime.now(datetime.timezone.utc)
            - datetime.timedelta(days=days)
        ).isoformat()
        connection = self._connect()
        try:
            cursor = connection.execute(
                "DELETE FROM session_events WHERE created_at < ?"
                " AND session_id IN ("
                "  SELECT id FROM agent_sessions"
                "  WHERE status IN ('completed', 'failed', 'cancelled')"
                " )",
                (cutoff,),
            )
            connection.commit()
            return cursor.rowcount
        finally:
            connection.close()

    def usage_summary(self, session_id: str) -> dict[str, Any]:
        connection = self._connect()
        try:
            rows = connection.execute(
                "SELECT * FROM session_usage WHERE session_id = ?"
                " ORDER BY provider, model",
                (session_id,),
            ).fetchall()
        finally:
            connection.close()
        breakdown = [dict(row) for row in rows]
        totals = {
            "input_tokens": sum(item["input_tokens"] for item in breakdown),
            "output_tokens": sum(item["output_tokens"] for item in breakdown),
            "cached_tokens": sum(item["cached_tokens"] for item in breakdown),
            "reasoning_tokens": sum(item["reasoning_tokens"] for item in breakdown),
            "total_tokens": sum(item["total_tokens"] for item in breakdown),
            "cost_usd": sum(item["cost_usd"] for item in breakdown),
            "cost_currency": breakdown[0]["cost_currency"] if breakdown else "USD",
            "requests": sum(item["requests"] for item in breakdown),
        }
        return {
            "currency": totals["cost_currency"],
            "totals": totals,
            "breakdown": breakdown,
        }


def _agent_run_row(row: sqlite3.Row) -> dict[str, Any]:
    value = dict(row)
    try:
        value["metadata"] = json.loads(value["metadata"]) if value["metadata"] else None
    except json.JSONDecodeError:
        value["metadata"] = None
    return value
