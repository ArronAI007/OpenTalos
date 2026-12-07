"""Persistent request log for the local model gateway."""

from __future__ import annotations

import csv
import datetime
import io
import json
import sqlite3
import uuid
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any

from storage.sqlite import connect as open_sqlite

# 009 §7.6-2: the only token total formula. SQL and Python both start here.
TOTAL_TOKENS_SQL = "(input_tokens + output_tokens + cached_tokens + cache_write_tokens)"
HEATMAP_WINDOW_SQL = "created_at >= date('now', '-370 day')"
SESSION_ACTIVE_GAP_SECONDS = 300

_SCHEMA = """
CREATE TABLE IF NOT EXISTS gateway_requests (
  id TEXT PRIMARY KEY,
  created_at TEXT NOT NULL,
  finished_at TEXT,
  model_requested TEXT NOT NULL,
  model_resolved TEXT,
  provider TEXT,
  account_name TEXT,
  stream INTEGER NOT NULL,
  client TEXT,
  client_name TEXT,
  session_id TEXT,
  turn_id TEXT,
  agent_run_id TEXT,
  parent_request_id TEXT,
  attempt INTEGER NOT NULL DEFAULT 1,
  billable INTEGER NOT NULL DEFAULT 1,
  status TEXT NOT NULL,
  http_status INTEGER,
  duration_ms INTEGER,
  input_tokens INTEGER NOT NULL DEFAULT 0,
  output_tokens INTEGER NOT NULL DEFAULT 0,
  cached_tokens INTEGER NOT NULL DEFAULT 0,
  reasoning_tokens INTEGER NOT NULL DEFAULT 0,
  cache_write_tokens INTEGER NOT NULL DEFAULT 0,
  source TEXT NOT NULL DEFAULT 'gateway',
  context_window INTEGER,
  ttft_ms INTEGER,
  reasoning_effort TEXT,
  cost_usd REAL,
  cost_currency TEXT NOT NULL DEFAULT 'USD',
  error TEXT,
  routing_trace TEXT
);
"""


class GatewayRequestLog:
    def __init__(self, path: Path) -> None:
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self._connect() as connection:
            connection.executescript(_SCHEMA)
            columns = {
                row["name"] for row in connection.execute("PRAGMA table_info(gateway_requests)")
            }
            if "routing_trace" not in columns:
                connection.execute("ALTER TABLE gateway_requests ADD COLUMN routing_trace TEXT")
            if "client_name" not in columns:
                connection.execute("ALTER TABLE gateway_requests ADD COLUMN client_name TEXT")
            if "cost_usd" not in columns:
                connection.execute("ALTER TABLE gateway_requests ADD COLUMN cost_usd REAL")
            if "cached_tokens" not in columns:
                connection.execute(
                    "ALTER TABLE gateway_requests ADD COLUMN cached_tokens INTEGER NOT NULL DEFAULT 0"
                )
            if "reasoning_tokens" not in columns:
                connection.execute(
                    "ALTER TABLE gateway_requests ADD COLUMN reasoning_tokens INTEGER NOT NULL DEFAULT 0"
                )
            if "cost_currency" not in columns:
                connection.execute(
                    "ALTER TABLE gateway_requests ADD COLUMN cost_currency TEXT NOT NULL DEFAULT 'USD'"
                )
            if "context_window" not in columns:
                connection.execute(
                    "ALTER TABLE gateway_requests ADD COLUMN context_window INTEGER"
                )
            if "cache_write_tokens" not in columns:
                connection.execute(
                    "ALTER TABLE gateway_requests ADD COLUMN cache_write_tokens INTEGER NOT NULL DEFAULT 0"
                )
            if "source" not in columns:
                connection.execute(
                    "ALTER TABLE gateway_requests ADD COLUMN source TEXT NOT NULL DEFAULT 'gateway'"
                )
            if "ttft_ms" not in columns:
                connection.execute(
                    "ALTER TABLE gateway_requests ADD COLUMN ttft_ms INTEGER"
                )
            if "reasoning_effort" not in columns:
                connection.execute(
                    "ALTER TABLE gateway_requests ADD COLUMN reasoning_effort TEXT"
                )
            connection.execute(
                "CREATE INDEX IF NOT EXISTS idx_gateway_requests_created"
                " ON gateway_requests(created_at)"
            )
            connection.execute(
                "CREATE INDEX IF NOT EXISTS idx_gateway_requests_parent_created"
                " ON gateway_requests(parent_request_id, created_at)"
            )
            connection.execute(
                "CREATE INDEX IF NOT EXISTS idx_gateway_requests_source_created"
                " ON gateway_requests(source, created_at)"
            )
            connection.execute(
                "CREATE INDEX IF NOT EXISTS idx_gateway_requests_session_created"
                " ON gateway_requests(source, session_id, created_at)"
            )
            connection.execute(
                "CREATE INDEX IF NOT EXISTS idx_gateway_requests_client_created"
                " ON gateway_requests(source, client_name, created_at)"
            )
            connection.execute(
                "CREATE INDEX IF NOT EXISTS idx_gateway_requests_model_created"
                " ON gateway_requests(source, model_resolved, created_at)"
            )
            for column, statement in (
                ("session_id", "ALTER TABLE gateway_requests ADD COLUMN session_id TEXT"),
                ("turn_id", "ALTER TABLE gateway_requests ADD COLUMN turn_id TEXT"),
                ("agent_run_id", "ALTER TABLE gateway_requests ADD COLUMN agent_run_id TEXT"),
                ("parent_request_id", "ALTER TABLE gateway_requests ADD COLUMN parent_request_id TEXT"),
                ("attempt", "ALTER TABLE gateway_requests ADD COLUMN attempt INTEGER NOT NULL DEFAULT 1"),
                ("billable", "ALTER TABLE gateway_requests ADD COLUMN billable INTEGER NOT NULL DEFAULT 1"),
            ):
                if column not in columns:
                    connection.execute(statement)

    def start(
        self,
        *,
        model_requested: str,
        stream: bool,
        client: str | None,
        client_name: str | None = None,
        session_id: str | None = None,
        turn_id: str | None = None,
        agent_run_id: str | None = None,
        parent_request_id: str | None = None,
        attempt: int = 1,
    ) -> dict[str, Any]:
        request_id = uuid.uuid4().hex
        with self._connect() as connection:
            connection.execute(
                "INSERT INTO gateway_requests"
                " (id, created_at, model_requested, stream, client, client_name,"
                " session_id, turn_id, agent_run_id, parent_request_id, attempt, status)"
                " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'running')",
                (
                    request_id,
                    _now(),
                    model_requested,
                    int(stream),
                    client,
                    client_name,
                    session_id,
                    turn_id,
                    agent_run_id,
                    parent_request_id,
                    max(1, int(attempt)),
                ),
            )
        return self.get(request_id)

    def finish(
        self,
        request_id: str,
        *,
        status: str,
        model_resolved: str | None = None,
        provider: str | None = None,
        account_name: str | None = None,
        http_status: int | None = None,
        duration_ms: int | None = None,
        input_tokens: int = 0,
        output_tokens: int = 0,
        cached_tokens: int = 0,
        cache_write_tokens: int = 0,
        reasoning_tokens: int = 0,
        context_window: int | None = None,
        cost_usd: float | None = None,
        cost_currency: str | None = None,
        error: str | None = None,
        billable: int = 1,
        ttft_ms: int | None = None,
        reasoning_effort: str | None = None,
    ) -> None:
        with self._connect() as connection:
            connection.execute(
                "UPDATE gateway_requests SET finished_at = ?, status = ?,"
                " model_resolved = ?, provider = ?, account_name = ?,"
                " http_status = ?, duration_ms = ?, input_tokens = ?,"
                " output_tokens = ?, cached_tokens = ?, cache_write_tokens = ?,"
                " reasoning_tokens = ?, context_window = ?, cost_usd = ?,"
                " cost_currency = COALESCE(?, cost_currency),"
                " error = ?, billable = ?, ttft_ms = ?, reasoning_effort = ? WHERE id = ?",
                (
                    _now(),
                    status,
                    model_resolved,
                    provider,
                    account_name,
                    http_status,
                    duration_ms,
                    input_tokens,
                    output_tokens,
                    cached_tokens,
                    cache_write_tokens,
                    reasoning_tokens,
                    context_window,
                    cost_usd,
                    cost_currency,
                    error,
                    int(billable),
                    ttft_ms,
                    reasoning_effort,
                    request_id,
                ),
            )

    def record_attempt(
        self,
        parent_request_id: str,
        *,
        attempt: int,
        model_resolved: str | None,
        provider: str | None,
        account_name: str | None,
        error: str,
        duration_ms: int = 0,
    ) -> dict[str, Any]:
        parent = self.get(parent_request_id)
        if parent is None:
            raise ValueError("parent request not found")
        attempt_id = uuid.uuid4().hex
        with self._connect() as connection:
            connection.execute(
                "INSERT INTO gateway_requests"
                " (id, created_at, finished_at, model_requested, model_resolved,"
                " provider, account_name, stream, client, client_name, session_id,"
                " turn_id, agent_run_id, parent_request_id, attempt, billable,"
                " status, duration_ms, error)"
                " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0, 'error', ?, ?)",
                (
                    attempt_id,
                    parent["created_at"],
                    _now(),
                    parent["model_requested"],
                    model_resolved,
                    provider,
                    account_name,
                    int(parent["stream"]),
                    parent["client"],
                    parent["client_name"],
                    parent["session_id"],
                    parent["turn_id"],
                    parent["agent_run_id"],
                    parent_request_id,
                    max(2, int(attempt)),
                    duration_ms,
                    error,
                ),
            )
        return self.get(attempt_id) or {}

    def get(self, request_id: str) -> dict[str, Any] | None:
        with self._connect() as connection:
            row = connection.execute(
                "SELECT * FROM gateway_requests WHERE id = ?", (request_id,)
            ).fetchone()
        return _row(row) if row else None

    def list(self, *, limit: int = 50) -> list[dict[str, Any]]:
        with self._connect() as connection:
            rows = connection.execute(
                "SELECT * FROM gateway_requests WHERE parent_request_id IS NULL"
                " ORDER BY created_at DESC, rowid DESC LIMIT ?",
                (max(1, min(limit, 200)),),
            ).fetchall()
        return [_row(row) for row in rows]

    def list_by_session(
        self, session_id: str, *, limit: int = 200
    ) -> list[dict[str, Any]]:
        with self._connect() as connection:
            rows = connection.execute(
                "SELECT * FROM gateway_requests WHERE session_id = ?"
                " ORDER BY created_at DESC, rowid DESC LIMIT ?",
                (session_id, max(1, min(limit, 1000))),
            ).fetchall()
        return [_row(row) for row in rows]

    def usage_totals(self, *, start: str | None = None) -> dict[str, Any]:
        where = " WHERE status = 'ok'"
        values: list[Any] = []
        if start:
            where += " AND created_at >= ?"
            values.append(start)
        with self._connect() as connection:
            row = connection.execute(
                "SELECT COUNT(*) AS requests,"
                " COALESCE(SUM(input_tokens + output_tokens + cached_tokens + cache_write_tokens), 0) AS total_tokens,"
                " COALESCE(SUM(cost_usd), 0) AS cost_usd"
                f" FROM gateway_requests{where}",
                values,
            ).fetchone()
        return {
            "requests": int(row["requests"]),
            "total_tokens": int(row["total_tokens"]),
            "cost_usd": float(row["cost_usd"] or 0),
        }

    def list_since(self, since: str, *, limit: int = 1000) -> list[dict[str, Any]]:
        with self._connect() as connection:
            rows = connection.execute(
                "SELECT * FROM gateway_requests WHERE created_at > ?"
                " ORDER BY created_at ASC, rowid ASC LIMIT ?",
                (since, max(1, min(limit, 5000))),
            ).fetchall()
        return [_row(row) for row in rows]

    def usage_by_account(self) -> dict[str, int]:
        with self._connect() as connection:
            rows = connection.execute(
                "SELECT provider, account_name, SUM(input_tokens + output_tokens) AS tokens"
                " FROM gateway_requests"
                " WHERE provider IS NOT NULL AND account_name IS NOT NULL"
                " AND status = 'ok'"
                " GROUP BY provider, account_name"
            ).fetchall()
        return {
            f"{row['provider']}/{row['account_name']}": int(row["tokens"] or 0)
            for row in rows
        }

    def usage_report(
        self,
        *,
        start: str | None = None,
        end: str | None = None,
        status: str | None = None,
        search: str | None = None,
        agent: str | None = None,
        model: str | None = None,
    ) -> dict[str, Any]:
        spec = FilterSpec(
            start=start,
            end=end,
            status=status,
            search=search,
            agent=agent,
            model=model,
        )
        where, values = spec.build()
        filter_where, base_values = spec.without_agent_model().build()

        def aggregate(expression: str) -> list[dict[str, Any]]:
            with self._connect() as connection:
                rows = connection.execute(
                    f"SELECT {expression} AS bucket,"
                    " COUNT(*) AS requests,"
                    " COALESCE(SUM(input_tokens + output_tokens + cached_tokens + cache_write_tokens), 0) AS total_tokens,"
                    " COALESCE(SUM(output_tokens), 0) AS output_tokens,"
                    " COALESCE(SUM(cached_tokens), 0) AS cached_tokens,"
                    " COALESCE(SUM(duration_ms), 0) AS duration_ms,"
                    " COALESCE(SUM(cost_usd), 0) AS cost_usd"
                    f" FROM gateway_requests{where}"
                    f" GROUP BY {expression} ORDER BY bucket",
                    values,
                ).fetchall()
            return [dict(row) for row in rows]

        with self._connect() as connection:
            filter_agents = connection.execute(
                "SELECT DISTINCT client_name FROM gateway_requests"
                f"{filter_where} AND client_name IS NOT NULL AND client_name != ''"
                " ORDER BY client_name",
                base_values,
            ).fetchall()
            filter_models = connection.execute(
                "SELECT DISTINCT model_resolved FROM gateway_requests"
                f"{filter_where} AND model_resolved IS NOT NULL AND model_resolved != ''"
                " ORDER BY model_resolved",
                base_values,
            ).fetchall()

            def grouped_series(expression: str) -> list[dict[str, Any]]:
                rows = connection.execute(
                    f"SELECT {expression} AS bucket,"
                    " model_resolved, provider, client_name,"
                    " COUNT(*) AS requests,"
                    " COALESCE(SUM(input_tokens + output_tokens + cached_tokens + cache_write_tokens), 0) AS total_tokens,"
                    " COALESCE(SUM(input_tokens), 0) AS input_tokens,"
                    " COALESCE(SUM(output_tokens), 0) AS output_tokens,"
                    " COALESCE(SUM(cached_tokens), 0) AS cached_tokens,"
                    " COALESCE(SUM(duration_ms), 0) AS duration_ms,"
                    " COALESCE(SUM(cost_usd), 0) AS cost_usd"
                    f" FROM gateway_requests{where}"
                    f" GROUP BY {expression}, model_resolved, provider, client_name"
                    " ORDER BY bucket",
                    values,
                ).fetchall()
                return [dict(row) for row in rows]

            summary = connection.execute(
                "SELECT COUNT(*) AS requests,"
                " COALESCE(SUM(input_tokens), 0) AS input_tokens,"
                " COALESCE(SUM(output_tokens), 0) AS output_tokens,"
                " COALESCE(SUM(cached_tokens), 0) AS cached_tokens,"
                " COALESCE(SUM(cache_write_tokens), 0) AS cache_write_tokens,"
                " COALESCE(SUM(reasoning_tokens), 0) AS reasoning_tokens,"
                " COALESCE(SUM(cost_usd), 0) AS cost_usd,"
                " COALESCE(SUM(CASE WHEN source = 'gateway' THEN output_tokens ELSE 0 END), 0) AS timed_output_tokens,"
                " COALESCE(SUM(CASE WHEN source = 'gateway' THEN duration_ms ELSE 0 END), 0) AS duration_ms,"
                " COALESCE(SUM(CASE WHEN source = 'session' THEN 1 ELSE 0 END), 0) AS session_requests,"
                " COALESCE(SUM(CASE WHEN source = 'gateway' THEN 1 ELSE 0 END), 0) AS gateway_requests,"
                " COALESCE(SUM(CASE WHEN billable = 1 AND cost_usd IS NULL THEN 1 ELSE 0 END), 0)"
                " AS unpriced_requests"
                f" FROM gateway_requests{where}",
                values,
            ).fetchone()
            heat_clauses, heat_values = spec.heatmap_clauses()
            heat_rows = connection.execute(
                "SELECT substr(created_at, 1, 10) AS bucket,"
                " COUNT(*) AS requests,"
                f" COALESCE(SUM({TOTAL_TOKENS_SQL}), 0) AS total_tokens,"
                " COALESCE(SUM(cached_tokens), 0) AS cached_tokens,"
                " COALESCE(SUM(cost_usd), 0) AS cost_usd"
                " FROM gateway_requests WHERE " + " AND ".join(heat_clauses)
                + " GROUP BY substr(created_at, 1, 10) ORDER BY bucket",
                heat_values,
            ).fetchall()
            breakdown_rows = connection.execute(
                "SELECT model_resolved, provider, account_name, client_name,"
                " COUNT(*) AS requests,"
                " COALESCE(SUM(input_tokens + output_tokens + cached_tokens + cache_write_tokens), 0) AS total_tokens,"
                " COALESCE(SUM(cached_tokens), 0) AS cached_tokens,"
                " COALESCE(SUM(cost_usd), 0) AS cost_usd"
                f" FROM gateway_requests{where}"
                " GROUP BY model_resolved, provider, account_name, client_name"
                " ORDER BY total_tokens DESC LIMIT 50",
                values,
            ).fetchall()
        total_in = int(summary["input_tokens"])
        cached = int(summary["cached_tokens"])
        return {
            "summary": {
                "requests": int(summary["requests"]),
                "input_tokens": total_in,
                "output_tokens": int(summary["output_tokens"]),
                "cached_tokens": cached,
                "cache_write_tokens": int(summary["cache_write_tokens"]),
                "session_requests": int(summary["session_requests"]),
                "gateway_requests": int(summary["gateway_requests"]),
                "reasoning_tokens": int(summary["reasoning_tokens"]),
                "cost_usd": float(summary["cost_usd"] or 0),
                "duration_ms": int(summary["duration_ms"] or 0),
                "timed_output_tokens": int(summary["timed_output_tokens"] or 0),
                "total_tokens": token_total(
                    total_in,
                    summary["output_tokens"],
                    cached,
                    summary["cache_write_tokens"],
                ),
                "unpriced_requests": int(summary["unpriced_requests"]),
                "cache_hit_rate": (
                    cached / (total_in + cached) * 100 if total_in + cached else 0
                ),
            },
            "hourly": aggregate("substr(created_at, 1, 13)"),
            "daily": aggregate("substr(created_at, 1, 10)"),
            "heatmap": [dict(row) for row in heat_rows],
            "daily_series": grouped_series("substr(created_at, 1, 10)"),
            "hourly_series": grouped_series("substr(created_at, 1, 13)"),
            "breakdown": [dict(row) for row in breakdown_rows],
            "filters": {
                "agents": [row["client_name"] for row in filter_agents],
                "models": [row["model_resolved"] for row in filter_models],
            },
        }

    def reprice_usage(
        self,
        custom_prices: dict[str, dict[str, Any]] | None = None,
        currency: str = "USD",
        *,
        force: bool = False,
    ) -> int:
        from model_platform.pricing import estimate_cost

        with self._connect() as connection:
            rows = connection.execute(
                "SELECT id, model_resolved, input_tokens, output_tokens,"
                " cached_tokens, cache_write_tokens, reasoning_tokens, billable"
                " FROM gateway_requests"
                + ("" if force else " WHERE cost_usd IS NULL OR cost_usd = 0")
            ).fetchall()
            updates = []
            for row in rows:
                cost = estimate_cost(
                    row["model_resolved"],
                    input_tokens=int(row["input_tokens"] or 0),
                    output_tokens=int(row["output_tokens"] or 0),
                    cached_tokens=int(row["cached_tokens"] or 0),
                    cache_write_tokens=int(row["cache_write_tokens"] or 0),
                    reasoning_tokens=int(row["reasoning_tokens"] or 0),
                    custom_price=(custom_prices or {}).get(row["model_resolved"]),
                )
                # Rejected rows are never billed, and unknown prices stay NULL so
                # deleting a price can roll history back to "unpriced".
                if int(row["billable"] or 0) == 0:
                    cost = None
                updates.append((cost, currency if cost is not None else None, row["id"]))
            if updates:
                connection.executemany(
                    "UPDATE gateway_requests SET cost_usd = ?, cost_currency = COALESCE(?, cost_currency)"
                    " WHERE id = ?",
                    updates,
                )
            return len(updates)

    def context_usage(self, *, start: str | None = None, end: str | None = None) -> list[dict[str, Any]]:
        clauses = ["parent_request_id IS NULL", "source = 'session'"]
        values: list[Any] = []
        if start:
            clauses.append("created_at >= ?")
            values.append(start)
        if end:
            clauses.append("created_at <= ?")
            values.append(end)
        where = " WHERE " + " AND ".join(clauses)
        with self._connect() as connection:
            rows = connection.execute(
                "SELECT client_name AS agent, COUNT(*) AS requests,"
                " COALESCE(AVG(input_tokens + cached_tokens), 0) AS avg_context,"
                " COALESCE(MAX(input_tokens + cached_tokens), 0) AS max_context,"
                " COALESCE(SUM(input_tokens), 0) AS input_tokens,"
                " COALESCE(SUM(cached_tokens), 0) AS cached_tokens,"
                " COALESCE(SUM(cost_usd), 0) AS cost_usd,"
                " COALESCE(SUM(duration_ms), 0) AS duration_ms"
                f" FROM gateway_requests{where}"
                " GROUP BY client_name ORDER BY requests DESC",
                values,
            ).fetchall()
        return [dict(row) for row in rows]

    def session_usage_report(
        self,
        *,
        start: str | None = None,
        end: str | None = None,
        model: str | None = None,
    ) -> dict[str, Any]:
        clauses = ["parent_request_id IS NULL", "source = 'session'", "session_id IS NOT NULL"]
        values: list[Any] = []
        if start:
            clauses.append("created_at >= ?")
            values.append(start)
        if end:
            clauses.append("created_at <= ?")
            values.append(end)
        if model:
            # Drill-down by model must narrow every aggregate, not just the row list.
            clauses.append("model_resolved = ?")
            values.append(model)
        where = " WHERE " + " AND ".join(clauses)
        with self._connect() as connection:
            rows = connection.execute(
                "SELECT session_id, client_name AS agent, model_resolved, provider,"
                " account_name, COUNT(*) AS requests,"
                " COALESCE(SUM(input_tokens), 0) AS input_tokens,"
                " COALESCE(SUM(output_tokens), 0) AS output_tokens,"
                " COALESCE(SUM(cached_tokens), 0) AS cached_tokens,"
                " COALESCE(SUM(cache_write_tokens), 0) AS cache_write_tokens,"
                " COALESCE(SUM(reasoning_tokens), 0) AS reasoning_tokens,"
                " COALESCE(SUM(cost_usd), 0) AS cost_usd,"
                " COALESCE(SUM(duration_ms), 0) AS duration_ms,"
                " MIN(created_at) AS started_at, MAX(created_at) AS finished_at"
                f" FROM gateway_requests{where}"
                " GROUP BY session_id, client_name, model_resolved, provider, account_name",
                values,
            ).fetchall()
            daily = connection.execute(
                "SELECT substr(created_at, 1, 10) AS day,"
                " COUNT(*) AS requests,"
                " COUNT(DISTINCT session_id) AS sessions,"
                " COALESCE(SUM(input_tokens), 0) AS input_tokens,"
                " COALESCE(SUM(output_tokens), 0) AS output_tokens,"
                " COALESCE(SUM(cached_tokens), 0) AS cached_tokens,"
                " COALESCE(SUM(cache_write_tokens), 0) AS cache_write_tokens,"
                " COALESCE(SUM(cost_usd), 0) AS cost_usd,"
                " COALESCE(SUM(duration_ms), 0) AS duration_ms"
                f" FROM gateway_requests{where}"
                " GROUP BY substr(created_at, 1, 10) ORDER BY day",
                values,
            ).fetchall()
            hourly = connection.execute(
                "SELECT strftime('%w', created_at) AS weekday,"
                " CAST(substr(created_at, 12, 2) AS INTEGER) AS hour,"
                " COUNT(*) AS requests,"
                " COUNT(DISTINCT session_id) AS sessions,"
                " COALESCE(SUM(input_tokens + output_tokens + cached_tokens + cache_write_tokens), 0) AS total_tokens"
                f" FROM gateway_requests{where}"
                " GROUP BY weekday, hour ORDER BY weekday, hour",
                values,
            ).fetchall()
            session_daily = connection.execute(
                "SELECT session_id, client_name AS agent, substr(created_at, 1, 10) AS day,"
                " COUNT(*) AS requests,"
                " COALESCE(SUM(input_tokens), 0) AS input_tokens,"
                " COALESCE(SUM(output_tokens), 0) AS output_tokens,"
                " COALESCE(SUM(cached_tokens), 0) AS cached_tokens,"
                " COALESCE(SUM(cache_write_tokens), 0) AS cache_write_tokens,"
                " COALESCE(SUM(cost_usd), 0) AS cost_usd,"
                " COALESCE(SUM(duration_ms), 0) AS duration_ms"
                f" FROM gateway_requests{where}"
                " GROUP BY session_id, client_name, substr(created_at, 1, 10)",
                values,
            ).fetchall()
            session_active = connection.execute(
                "WITH ordered AS ("
                " SELECT session_id, client_name,"
                " (julianday(created_at) - julianday(LAG(created_at) OVER ("
                " PARTITION BY session_id, client_name ORDER BY created_at"
                " ))) * 86400 AS gap"
                f" FROM gateway_requests{where}"
                " )"
                " SELECT session_id, client_name,"
                f" ROUND(COALESCE(SUM(CASE WHEN gap <= {SESSION_ACTIVE_GAP_SECONDS}"
                f" THEN gap ELSE 0 END), 0), 3) AS active_seconds"
                " FROM ordered GROUP BY session_id, client_name",
                values,
            ).fetchall()
            session_hourly = connection.execute(
                "SELECT session_id, client_name AS agent,"
                " strftime('%w', created_at) AS weekday,"
                " CAST(substr(created_at, 12, 2) AS INTEGER) AS hour,"
                " COUNT(*) AS requests,"
                f" COALESCE(SUM({TOTAL_TOKENS_SQL}), 0) AS total_tokens"
                f" FROM gateway_requests{where}"
                " GROUP BY session_id, client_name, weekday, hour",
                values,
            ).fetchall()
            models = connection.execute(
                "SELECT model_resolved, provider,"
                " COUNT(*) AS requests, COUNT(DISTINCT session_id) AS sessions,"
                " COALESCE(SUM(input_tokens + output_tokens), 0) AS total_tokens,"
                " COALESCE(SUM(cost_usd), 0) AS cost_usd"
                f" FROM gateway_requests{where}"
                " GROUP BY model_resolved, provider ORDER BY total_tokens DESC",
                values,
            ).fetchall()
            tools = connection.execute(
                "SELECT COUNT(*) AS requests FROM gateway_requests"
                f"{where}",
                values,
            ).fetchone()
        return {
            "session_rows": [dict(row) for row in rows],
            "daily": [dict(row) for row in daily],
            "hourly": [dict(row) for row in hourly],
            "models": [dict(row) for row in models],
            "session_daily": [dict(row) for row in session_daily],
            "session_hourly": [dict(row) for row in session_hourly],
            "session_active": [dict(row) for row in session_active],
            "requests": int(tools["requests"] if tools else 0),
        }

    def session_tokens_by_session(self) -> dict[tuple[str, str], int]:
        """Session tokens keyed by (agent label, session id); cache reads excluded."""
        with self._connect() as connection:
            rows = connection.execute(
                "SELECT client_name, session_id,"
                " COALESCE(SUM(input_tokens + output_tokens), 0) AS tokens"
                " FROM gateway_requests"
                " WHERE source = 'session' AND parent_request_id IS NULL"
                " AND session_id IS NOT NULL AND client_name IS NOT NULL"
                " GROUP BY client_name, session_id"
            ).fetchall()
        return {
            (str(row["client_name"]), str(row["session_id"])): int(row["tokens"] or 0)
            for row in rows
        }

    def import_session_usage(self, rows: list[dict[str, Any]]) -> int:
        if not rows:
            return 0
        with self._connect() as connection:
            before = connection.total_changes
            connection.executemany(
                "INSERT OR IGNORE INTO gateway_requests"
                " (id, created_at, finished_at, model_requested, model_resolved,"
                " provider, account_name, stream, client, client_name, session_id,"
                " turn_id, agent_run_id, parent_request_id, attempt, billable,"
                " status, http_status, duration_ms, ttft_ms, input_tokens, output_tokens,"
                " cached_tokens, cache_write_tokens, reasoning_tokens,"
                " context_window, cost_usd, cost_currency, source, reasoning_effort)"
                " VALUES (?, ?, ?, ?, ?, ?, ?, 1, ?, ?, ?, NULL, NULL, NULL, 1, 1,"
                " 'ok', 200, ?, ?, ?, ?, ?, ?, ?, NULL, ?, ?, 'session', ?)",
                [
                    (
                        row["id"],
                        row["created_at"],
                        row["created_at"],
                        row["model_requested"],
                        row["model_resolved"],
                        row["provider"],
                        row["account_name"],
                        row["client_name"],
                        row["client_name"],
                        row.get("session_id"),
                        row["duration_ms"],
                        row.get("ttft_ms"),
                        row["input_tokens"],
                        row["output_tokens"],
                        row["cached_tokens"],
                        row.get("cache_write_tokens", 0),
                        row.get("reasoning_tokens", 0),
                        row.get("cost_usd", 0.0),
                        row.get("cost_currency", "USD"),
                        row.get("reasoning_effort"),
                    )
                    for row in rows
                ],
            )
            return int(connection.total_changes - before)

    def query_requests(
        self,
        *,
        start: str | None = None,
        end: str | None = None,
        status: str | None = None,
        search: str | None = None,
        agent: str | None = None,
        model: str | None = None,
        limit: int = 100,
        offset: int = 0,
    ) -> dict[str, Any]:
        spec = FilterSpec(
            start=start,
            end=end,
            status=status,
            search=search,
            agent=agent,
            model=model,
        )
        where, values = spec.build()
        limit = max(1, min(limit, 500))
        offset = max(0, offset)
        with self._connect() as connection:
            summary = connection.execute(
                "SELECT COUNT(*) AS requests,"
                " COALESCE(SUM(input_tokens), 0) AS input_tokens,"
                " COALESCE(SUM(output_tokens), 0) AS output_tokens,"
                " COALESCE(SUM(cached_tokens), 0) AS cached_tokens,"
                " COALESCE(SUM(cache_write_tokens), 0) AS cache_write_tokens,"
                " COALESCE(SUM(reasoning_tokens), 0) AS reasoning_tokens,"
                " COALESCE(SUM(cost_usd), 0) AS cost_usd,"
                " COALESCE(SUM(CASE WHEN source = 'gateway' THEN output_tokens ELSE 0 END), 0) AS timed_output_tokens,"
                " COALESCE(SUM(CASE WHEN source = 'gateway' THEN duration_ms ELSE 0 END), 0) AS duration_ms,"
                " COALESCE(SUM(CASE WHEN source = 'session' THEN 1 ELSE 0 END), 0) AS session_requests,"
                " COALESCE(SUM(CASE WHEN source = 'gateway' THEN 1 ELSE 0 END), 0) AS gateway_requests,"
                " COALESCE(SUM(CASE WHEN billable = 1 AND cost_usd IS NULL THEN 1 ELSE 0 END), 0) AS unpriced_requests"
                f" FROM gateway_requests{where}",
                values,
            ).fetchone()
            rows = connection.execute(
                "SELECT * FROM gateway_requests"
                f"{where} ORDER BY created_at DESC, rowid DESC LIMIT ? OFFSET ?",
                (*values, limit, offset),
            ).fetchall()
        total = int(summary["requests"])
        input_tokens = int(summary["input_tokens"])
        cached_tokens = int(summary["cached_tokens"])
        return {
            "requests": [_row(row) for row in rows],
            "total": total,
            "limit": limit,
            "offset": offset,
            "summary": {
                "requests": total,
                "input_tokens": input_tokens,
                "output_tokens": int(summary["output_tokens"]),
                "cached_tokens": cached_tokens,
                "cache_write_tokens": int(summary["cache_write_tokens"]),
                "reasoning_tokens": int(summary["reasoning_tokens"]),
                "total_tokens": token_total(
                    input_tokens,
                    summary["output_tokens"],
                    cached_tokens,
                    summary["cache_write_tokens"],
                ),
                "cost_usd": float(summary["cost_usd"] or 0),
                "unpriced_requests": int(summary["unpriced_requests"]),
                "duration_ms": int(summary["duration_ms"] or 0),
                "cache_hit_rate": (
                    cached_tokens / (input_tokens + cached_tokens) * 100
                    if input_tokens + cached_tokens
                    else 0
                ),
            },
        }

    def account_health(self) -> list[dict[str, Any]]:
        cutoff = (
            datetime.datetime.now(datetime.timezone.utc)
            - datetime.timedelta(days=7)
        ).strftime("%Y-%m-%dT%H:%M:%S")
        with self._connect() as connection:
            rows = connection.execute(
                "SELECT provider, account_name, MAX(created_at) AS last_used_at,"
                " COUNT(*) AS requests,"
                " COALESCE(SUM(input_tokens + output_tokens + cached_tokens + cache_write_tokens), 0) AS total_tokens,"
                " COALESCE(SUM(cost_usd), 0) AS cost_usd"
                " FROM gateway_requests"
                " WHERE status = 'ok' AND provider IS NOT NULL"
                " AND account_name IS NOT NULL"
                " GROUP BY provider, account_name"
                " ORDER BY last_used_at DESC"
            ).fetchall()
            daily_rows = connection.execute(
                "SELECT provider, account_name,"
                " substr(created_at, 1, 10) AS day,"
                " COALESCE(SUM(input_tokens + output_tokens + cached_tokens + cache_write_tokens), 0) AS total_tokens,"
                " COALESCE(SUM(cost_usd), 0) AS cost_usd"
                " FROM gateway_requests"
                " WHERE status = 'ok' AND provider IS NOT NULL"
                " AND account_name IS NOT NULL AND created_at >= ?"
                " GROUP BY provider, account_name, day"
                " ORDER BY day",
                (cutoff,),
            ).fetchall()
        daily: dict[tuple[str, str], list[dict[str, Any]]] = {}
        for row in daily_rows:
            daily.setdefault((row["provider"], row["account_name"]), []).append(dict(row))
        result = []
        for row in rows:
            item = dict(row)
            item["days"] = daily.get((row["provider"], row["account_name"]), [])
            result.append(item)
        return result

    def usage_summary(self) -> dict[str, Any]:
        with self._connect() as connection:
            totals = connection.execute(
                "SELECT COUNT(*) AS requests,"
                " COALESCE(SUM(input_tokens), 0) AS input_tokens,"
                " COALESCE(SUM(output_tokens), 0) AS output_tokens,"
                " COALESCE(SUM(cached_tokens), 0) AS cached_tokens,"
                " COALESCE(SUM(cache_write_tokens), 0) AS cache_write_tokens,"
                " COALESCE(SUM(reasoning_tokens), 0) AS reasoning_tokens,"
                " COALESCE(SUM(cost_usd), 0) AS cost_usd,"
                " COALESCE(SUM(CASE WHEN billable = 1 AND cost_usd IS NULL THEN 1 ELSE 0 END), 0)"
                " AS unpriced_requests"
                " FROM gateway_requests WHERE parent_request_id IS NULL"
            ).fetchone()
            by_account = connection.execute(
                "SELECT provider, account_name,"
                " SUM(input_tokens) AS input_tokens,"
                " SUM(output_tokens) AS output_tokens,"
                " SUM(input_tokens + output_tokens + cached_tokens + cache_write_tokens) AS total_tokens,"
                " COALESCE(SUM(cached_tokens), 0) AS cached_tokens,"
                " COALESCE(SUM(reasoning_tokens), 0) AS reasoning_tokens,"
                " COALESCE(SUM(cost_usd), 0) AS cost_usd,"
                " COUNT(*) AS requests"
                " FROM gateway_requests"
                " WHERE status = 'ok' AND provider IS NOT NULL"
                " AND parent_request_id IS NULL"
                " GROUP BY provider, account_name"
                " ORDER BY total_tokens DESC"
            ).fetchall()
            by_provider = connection.execute(
                "SELECT provider,"
                " SUM(input_tokens) AS input_tokens,"
                " SUM(output_tokens) AS output_tokens,"
                " SUM(input_tokens + output_tokens + cached_tokens + cache_write_tokens) AS total_tokens,"
                " COALESCE(SUM(cached_tokens), 0) AS cached_tokens,"
                " COALESCE(SUM(reasoning_tokens), 0) AS reasoning_tokens,"
                " COALESCE(SUM(cost_usd), 0) AS cost_usd,"
                " COUNT(*) AS requests"
                " FROM gateway_requests"
                " WHERE status = 'ok' AND provider IS NOT NULL"
                " AND parent_request_id IS NULL"
                " GROUP BY provider"
                " ORDER BY total_tokens DESC"
            ).fetchall()
            by_context = connection.execute(
                "SELECT model_resolved, provider, account_name,"
                " COUNT(*) AS requests,"
                " AVG(input_tokens) AS avg_input_tokens,"
                " MAX(input_tokens) AS max_input_tokens,"
                " MAX(context_window) AS context_window"
                " FROM gateway_requests"
                " WHERE status = 'ok' AND model_resolved IS NOT NULL"
                " AND parent_request_id IS NULL"
                " AND context_window IS NOT NULL AND context_window > 0"
                " GROUP BY model_resolved, provider, account_name"
                " ORDER BY requests DESC"
            ).fetchall()
            by_client = connection.execute(
                "SELECT COALESCE(client_name, 'unknown') AS client_name,"
                " SUM(input_tokens) AS input_tokens,"
                " SUM(output_tokens) AS output_tokens,"
                " SUM(input_tokens + output_tokens + cached_tokens + cache_write_tokens) AS total_tokens,"
                " COALESCE(SUM(cached_tokens), 0) AS cached_tokens,"
                " COALESCE(SUM(reasoning_tokens), 0) AS reasoning_tokens,"
                " COALESCE(SUM(cost_usd), 0) AS cost_usd,"
                " COUNT(*) AS requests"
                " FROM gateway_requests"
                " WHERE status = 'ok' AND parent_request_id IS NULL"
                " GROUP BY COALESCE(client_name, 'unknown')"
                " ORDER BY total_tokens DESC"
            ).fetchall()
        input_tokens = int(totals["input_tokens"])
        cached_tokens = int(totals["cached_tokens"])
        return {
            "requests": int(totals["requests"]),
            "input_tokens": input_tokens,
            "output_tokens": int(totals["output_tokens"]),
            "cached_tokens": cached_tokens,
            "cache_write_tokens": int(totals["cache_write_tokens"]),
            "reasoning_tokens": int(totals["reasoning_tokens"]),
            "total_tokens": token_total(
                input_tokens,
                totals["output_tokens"],
                cached_tokens,
                totals["cache_write_tokens"],
            ),
            "cache_hit_rate": (
                cached_tokens / (input_tokens + cached_tokens) * 100
                if input_tokens + cached_tokens
                else 0
            ),
            "unpriced_requests": int(totals["unpriced_requests"]),
            "cost_usd": float(totals["cost_usd"] or 0),
            "accounts": [dict(row) for row in by_account],
            "providers": [dict(row) for row in by_provider],
            "clients": [dict(row) for row in by_client],
            "contexts": [dict(row) for row in by_context],
        }

    def export_csv(
        self,
        *,
        limit: int = 500000,
        start: str | None = None,
        end: str | None = None,
        status: str | None = None,
        search: str | None = None,
        agent: str | None = None,
        model: str | None = None,
        provider: str | None = None,
        account_name: str | None = None,
        client_name: str | None = None,
    ) -> str:
        spec = FilterSpec(
            start=start,
            end=end,
            status=status,
            search=search,
            agent=agent,
            model=model,
        )
        clauses, values = spec.clauses()
        for column, value in (
            ("provider", provider),
            ("account_name", account_name),
            ("client_name", client_name),
        ):
            if value:
                clauses.append(f"{column} = ?")
                values.append(value)
        where = f" WHERE {' AND '.join(clauses)}"
        values.append(max(1, min(limit, 500000)))
        with self._connect() as connection:
            rows = connection.execute(
                "SELECT * FROM gateway_requests"
                f"{where}"
                " ORDER BY created_at DESC, rowid DESC LIMIT ?",
                values,
            ).fetchall()
        output = io.StringIO()
        writer = csv.writer(output)
        writer.writerow(
            [
                "id",
                "created_at",
                "finished_at",
                "model_requested",
                "model_resolved",
                "provider",
                "account_name",
                "client_name",
                "session_id",
                "turn_id",
                "agent_run_id",
                "parent_request_id",
                "attempt",
                "billable",
                "stream",
                "status",
                "http_status",
                "duration_ms",
                "ttft_ms",
                "reasoning_effort",
                "input_tokens",
                "output_tokens",
                "cached_tokens",
                "cache_write_tokens",
                "reasoning_tokens",
                "source",
                "context_window",
                "total_tokens",
                "cost_usd",
                "cost_currency",
                "error",
            ]
        )
        for row in rows:
            value = _row(row)
            writer.writerow(
                [
                    value["id"],
                    value["created_at"],
                    value["finished_at"],
                    value["model_requested"],
                    value["model_resolved"],
                    value["provider"],
                    value["account_name"],
                    value["client_name"],
                    value["session_id"],
                    value["turn_id"],
                    value["agent_run_id"],
                    value["parent_request_id"],
                    value["attempt"],
                    value["billable"],
                    int(value["stream"]),
                    value["status"],
                    value["http_status"],
                    value["duration_ms"],
                    value["ttft_ms"],
                    value["reasoning_effort"],
                    value["input_tokens"],
                    value["output_tokens"],
                    value["cached_tokens"],
                    value["cache_write_tokens"],
                    value["reasoning_tokens"],
                    value["source"],
                    value["context_window"],
                    value["total_tokens"],
                    value["cost_usd"],
                    value["cost_currency"],
                    value["error"],
                ]
            )
        return output.getvalue()

    def set_routing_trace(self, request_id: str, trace: dict[str, Any]) -> None:
        with self._connect() as connection:
            connection.execute(
                "UPDATE gateway_requests SET routing_trace = ? WHERE id = ?",
                (json.dumps(trace, ensure_ascii=False), request_id),
            )

    def _connect(self) -> sqlite3.Connection:
        return open_sqlite(self.path)


def _row(row: sqlite3.Row) -> dict[str, Any]:
    value = dict(row)
    value["stream"] = bool(value["stream"])
    value["total_tokens"] = token_total(
        value.get("input_tokens"),
        value.get("output_tokens"),
        value.get("cached_tokens"),
        value.get("cache_write_tokens"),
    )
    # NULL keeps "no price" distinct from "priced, zero tokens".
    value["cost_usd"] = None if value.get("cost_usd") is None else float(value["cost_usd"])
    value["billable"] = int(value.get("billable") or 0)
    value["unpriced"] = value["cost_usd"] is None and value["billable"] == 1
    # No usage recorded at all: the UI must print "unknown", and aggregates
    # must not treat the zeros as measured values (FR-006).
    value["tokens_missing"] = value["total_tokens"] == 0
    value["cached_tokens"] = int(value.get("cached_tokens") or 0)
    value["cache_write_tokens"] = int(value.get("cache_write_tokens") or 0)
    value["reasoning_tokens"] = int(value.get("reasoning_tokens") or 0)
    value["source"] = value.get("source") or "gateway"
    trace = value.get("routing_trace")
    value["routing_trace"] = json.loads(trace) if trace else None
    return value


def token_total(
    input_tokens: Any = 0,
    output_tokens: Any = 0,
    cached_tokens: Any = 0,
    cache_write_tokens: Any = 0,
) -> int:
    """Total tokens including cache reads and cache writes."""
    return (
        int(input_tokens or 0)
        + int(output_tokens or 0)
        + int(cached_tokens or 0)
        + int(cache_write_tokens or 0)
    )


@dataclass(frozen=True)
class FilterSpec:
    """The one set of usage filters every surface (list/report/heatmap/CSV) shares."""

    start: str | None = None
    end: str | None = None
    status: str | None = None
    search: str | None = None
    agent: str | None = None
    model: str | None = None

    def clauses(self) -> tuple[list[str], list[Any]]:
        clauses = ["parent_request_id IS NULL"]
        values: list[Any] = []
        if self.start:
            clauses.append("created_at >= ?")
            values.append(self.start)
        if self.end:
            clauses.append("created_at <= ?")
            values.append(self.end)
        if self.status == "failed":
            clauses.append("status != 'ok'")
        elif self.status == "retry_success":
            clauses.append(
                "status = 'ok' AND EXISTS ("
                "SELECT 1 FROM gateway_requests child"
                " WHERE child.parent_request_id = gateway_requests.id)"
            )
        elif self.status:
            clauses.append("status = ?")
            values.append(self.status)
        if self.search:
            needle = f"%{self.search.strip()}%"
            clauses.append(
                "(id LIKE ? OR model_requested LIKE ? OR model_resolved LIKE ?"
                " OR provider LIKE ? OR account_name LIKE ? OR client_name LIKE ?)"
            )
            values.extend([needle] * 6)
        if self.agent:
            clauses.append("client_name = ?")
            values.append(self.agent)
        if self.model:
            clauses.append("model_resolved = ?")
            values.append(self.model)
        return clauses, values

    def build(self) -> tuple[str, list[Any]]:
        clauses, values = self.clauses()
        return " WHERE " + " AND ".join(clauses), values

    def without_agent_model(self) -> "FilterSpec":
        """Dropdown options ignore the agent/model choice itself."""
        return replace(self, agent=None, model=None)

    def heatmap_clauses(self) -> tuple[list[str], list[Any]]:
        """53-week heatmap: fixed window, still honours status/agent/model/search."""
        heat = replace(self, start=None, end=None)
        clauses, values = heat.clauses()
        clauses.insert(1, HEATMAP_WINDOW_SQL)
        return clauses, values


def _now() -> str:
    return datetime.datetime.now().strftime("%Y-%m-%dT%H:%M:%S.%f")
