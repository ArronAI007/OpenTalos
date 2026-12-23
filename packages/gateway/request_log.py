"""Persistent request log for the local model gateway."""

from __future__ import annotations

import datetime
import json
import sqlite3
import uuid
from collections.abc import Iterator
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any

from storage.sqlite import connect as open_sqlite

# 009 §7.6-2: the only token total formula. SQL and Python both start here.
TOTAL_TOKENS_SQL = "(input_tokens + output_tokens + cached_tokens + cache_write_tokens)"
HEATMAP_WINDOW_SQL = "created_at >= date('now', '-370 day')"
SESSION_ACTIVE_GAP_SECONDS = 300
ROLLUP_FORMAT = "2"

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
  routing_trace TEXT,
  failure_class TEXT,
  warnings TEXT,
  excluded TEXT
);

CREATE TABLE IF NOT EXISTS gateway_candidate_health (
  account_id TEXT NOT NULL,
  model_id TEXT NOT NULL,
  consecutive_failures INTEGER NOT NULL DEFAULT 0,
  cooldown_until TEXT,
  updated_at TEXT NOT NULL,
  PRIMARY KEY (account_id, model_id)
);

CREATE TABLE IF NOT EXISTS usage_hourly (
  bucket_hour TEXT NOT NULL,
  model_resolved TEXT,
  provider TEXT,
  account_name TEXT,
  client_name TEXT,
  source TEXT NOT NULL,
  ok INTEGER NOT NULL,
  requests INTEGER NOT NULL,
  input_tokens INTEGER NOT NULL,
  output_tokens INTEGER NOT NULL,
  cached_tokens INTEGER NOT NULL,
  cache_write_tokens INTEGER NOT NULL,
  reasoning_tokens INTEGER NOT NULL,
  duration_ms INTEGER NOT NULL,
  gateway_output_tokens INTEGER NOT NULL,
  gateway_duration_ms INTEGER NOT NULL,
  cost_usd REAL NOT NULL,
  unpriced_requests INTEGER NOT NULL,
  PRIMARY KEY (bucket_hour, model_resolved, provider, account_name, client_name, source, ok)
);
CREATE INDEX IF NOT EXISTS idx_usage_hourly_bucket ON usage_hourly(bucket_hour);

CREATE TABLE IF NOT EXISTS usage_session_hourly (
  bucket_hour TEXT NOT NULL,
  session_id TEXT NOT NULL,
  client_name TEXT,
  requests INTEGER NOT NULL,
  input_tokens INTEGER NOT NULL,
  output_tokens INTEGER NOT NULL,
  cached_tokens INTEGER NOT NULL,
  cache_write_tokens INTEGER NOT NULL,
  reasoning_tokens INTEGER NOT NULL,
  duration_ms INTEGER NOT NULL,
  cost_usd REAL NOT NULL,
  first_at TEXT,
  last_at TEXT,
  active_within REAL NOT NULL,
  PRIMARY KEY (bucket_hour, session_id, client_name)
);
CREATE INDEX IF NOT EXISTS idx_usage_session_hourly_bucket ON usage_session_hourly(bucket_hour);

CREATE TABLE IF NOT EXISTS usage_session_model_daily (
  bucket_day TEXT NOT NULL,
  session_id TEXT NOT NULL,
  client_name TEXT,
  model_resolved TEXT,
  provider TEXT,
  account_name TEXT,
  requests INTEGER NOT NULL,
  input_tokens INTEGER NOT NULL,
  output_tokens INTEGER NOT NULL,
  cached_tokens INTEGER NOT NULL,
  cache_write_tokens INTEGER NOT NULL,
  reasoning_tokens INTEGER NOT NULL,
  duration_ms INTEGER NOT NULL,
  cost_usd REAL NOT NULL,
  unpriced_requests INTEGER NOT NULL DEFAULT 0,
  first_at TEXT,
  last_at TEXT,
  PRIMARY KEY (bucket_day, session_id, client_name, model_resolved, provider, account_name)
);
CREATE INDEX IF NOT EXISTS idx_usage_session_model_daily_session
  ON usage_session_model_daily(session_id, bucket_day);

CREATE TABLE IF NOT EXISTS usage_rollup_state (
  id INTEGER PRIMARY KEY CHECK (id = 1),
  last_rowid INTEGER NOT NULL,
  rows INTEGER NOT NULL,
  ledger_revision TEXT NOT NULL,
  cost_revision TEXT NOT NULL,
  built_at TEXT
);

CREATE TABLE IF NOT EXISTS usage_meta (
  key TEXT PRIMARY KEY,
  value TEXT NOT NULL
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
            for column, statement in (
                ("failure_class", "ALTER TABLE gateway_requests ADD COLUMN failure_class TEXT"),
                ("warnings", "ALTER TABLE gateway_requests ADD COLUMN warnings TEXT"),
                ("excluded", "ALTER TABLE gateway_requests ADD COLUMN excluded TEXT"),
                ("protocol", "ALTER TABLE gateway_requests ADD COLUMN protocol TEXT"),
                ("usage_estimated", "ALTER TABLE gateway_requests ADD COLUMN usage_estimated INTEGER NOT NULL DEFAULT 0"),
                ("tenant_id", "ALTER TABLE gateway_requests ADD COLUMN tenant_id TEXT"),
                ("key_id", "ALTER TABLE gateway_requests ADD COLUMN key_id TEXT"),
            ):
                if column not in columns:
                    connection.execute(statement)
            connection.execute(
                "CREATE INDEX IF NOT EXISTS idx_gateway_requests_tenant_created"
                " ON gateway_requests(tenant_id, created_at)"
            )
            connection.execute(
                "CREATE INDEX IF NOT EXISTS idx_gateway_requests_key_created"
                " ON gateway_requests(key_id, created_at)"
            )
            rollup_columns = {
                row["name"]
                for row in connection.execute("PRAGMA table_info(usage_session_model_daily)")
            }
            if "unpriced_requests" not in rollup_columns:
                connection.execute(
                    "ALTER TABLE usage_session_model_daily"
                    " ADD COLUMN unpriced_requests INTEGER NOT NULL DEFAULT 0"
                )
                # Stale rollups lack the new column: force a rebuild.
                connection.execute("DELETE FROM usage_rollup_state")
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
        request_id: str | None = None,
        protocol: str | None = None,
        tenant_id: str | None = None,
        key_id: str | None = None,
    ) -> dict[str, Any]:
        request_id = request_id or uuid.uuid4().hex
        if self.get(request_id) is not None:
            request_id = uuid.uuid4().hex
        with self._connect() as connection:
            connection.execute(
                "INSERT INTO gateway_requests"
                " (id, created_at, model_requested, stream, client, client_name,"
                " session_id, turn_id, agent_run_id, parent_request_id, attempt, status,"
                " protocol, tenant_id, key_id)"
                " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'running', ?, ?, ?)",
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
                    protocol,
                    tenant_id,
                    key_id,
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
        failure_class: str | None = None,
        warnings: list[dict[str, Any]] | None = None,
        excluded: list[dict[str, Any]] | None = None,
        usage_estimated: bool = False,
    ) -> None:
        warnings_json = json.dumps(warnings, ensure_ascii=False) if warnings else None
        excluded_json = json.dumps(excluded, ensure_ascii=False) if excluded else None
        with self._connect() as connection:
            connection.execute(
                "UPDATE gateway_requests SET finished_at = ?, status = ?,"
                " model_resolved = ?, provider = ?, account_name = ?,"
                " http_status = ?, duration_ms = ?, input_tokens = ?,"
                " output_tokens = ?, cached_tokens = ?, cache_write_tokens = ?,"
                " reasoning_tokens = ?, context_window = ?, cost_usd = ?,"
                " cost_currency = COALESCE(?, cost_currency),"
                " error = ?, billable = ?, ttft_ms = ?, reasoning_effort = ?,"
                " failure_class = ?, warnings = ?, excluded = ?, usage_estimated = ?"
                " WHERE id = ?",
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
                    failure_class,
                    warnings_json,
                    excluded_json,
                    1 if usage_estimated else 0,
                    request_id,
                ),
            )
            _bump_revision(connection, "ledger_revision")

    def set_routing_context(
        self,
        request_id: str,
        *,
        warnings: list[dict[str, Any]] | None = None,
        excluded: list[dict[str, Any]] | None = None,
    ) -> None:
        with self._connect() as connection:
            connection.execute(
                "UPDATE gateway_requests SET warnings = COALESCE(?, warnings),"
                " excluded = COALESCE(?, excluded) WHERE id = ?",
                (
                    json.dumps(warnings, ensure_ascii=False) if warnings else None,
                    json.dumps(excluded, ensure_ascii=False) if excluded else None,
                    request_id,
                ),
            )

    # ---- candidate health (016 US4) -----------------------------------
    def get_candidate_health(
        self, account_id: str, model_id: str, now: datetime.datetime | None = None
    ) -> dict[str, Any]:
        with self._connect() as connection:
            row = connection.execute(
                "SELECT * FROM gateway_candidate_health WHERE account_id = ? AND model_id = ?",
                (account_id, model_id),
            ).fetchone()
        if row is None:
            return {"account_id": account_id, "model_id": model_id,
                    "consecutive_failures": 0, "cooldown_until": None,
                    "in_cooldown": False}
        payload = dict(row)
        current = now or datetime.datetime.now(datetime.UTC)
        cooldown = payload.get("cooldown_until")
        in_cooldown = False
        if cooldown:
            try:
                until = datetime.datetime.fromisoformat(cooldown)
                in_cooldown = until > current
            except ValueError:
                in_cooldown = False
        payload["in_cooldown"] = in_cooldown
        return payload

    def record_candidate_failure(
        self,
        account_id: str,
        model_id: str,
        *,
        threshold: int,
        cooldown_seconds: int,
        now: datetime.datetime | None = None,
    ) -> dict[str, Any]:
        current = now or datetime.datetime.now(datetime.UTC)
        existing = self.get_candidate_health(account_id, model_id, current)
        failures = int(existing.get("consecutive_failures") or 0) + 1
        cooldown_until = None
        if failures >= max(1, threshold):
            cooldown_until = (current + datetime.timedelta(seconds=max(1, cooldown_seconds))).replace(microsecond=0).isoformat()
        with self._connect() as connection:
            connection.execute(
                "INSERT INTO gateway_candidate_health"
                " (account_id, model_id, consecutive_failures, cooldown_until, updated_at)"
                " VALUES (?, ?, ?, ?, ?)"
                " ON CONFLICT(account_id, model_id) DO UPDATE SET"
                " consecutive_failures = excluded.consecutive_failures,"
                " cooldown_until = excluded.cooldown_until,"
                " updated_at = excluded.updated_at",
                (account_id, model_id, failures, cooldown_until, _now()),
            )
        return {"account_id": account_id, "model_id": model_id,
                "consecutive_failures": failures, "cooldown_until": cooldown_until}

    def record_candidate_success(self, account_id: str, model_id: str) -> None:
        with self._connect() as connection:
            connection.execute(
                "INSERT INTO gateway_candidate_health"
                " (account_id, model_id, consecutive_failures, cooldown_until, updated_at)"
                " VALUES (?, ?, 0, NULL, ?)"
                " ON CONFLICT(account_id, model_id) DO UPDATE SET"
                " consecutive_failures = 0, cooldown_until = NULL, updated_at = excluded.updated_at",
                (account_id, model_id, _now()),
            )

    def list_candidate_health(self) -> list[dict[str, Any]]:
        with self._connect() as connection:
            rows = connection.execute("SELECT * FROM gateway_candidate_health").fetchall()
        return [dict(row) for row in rows]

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
        failure_class: str | None = None,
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
                " status, duration_ms, error, failure_class)"
                " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0, 'error', ?, ?, ?)",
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
                    failure_class,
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

    def latest_error(self) -> str | None:
        with self._connect() as connection:
            row = connection.execute(
                "SELECT error FROM gateway_requests WHERE status = 'error'"
                " AND error IS NOT NULL ORDER BY created_at DESC, rowid DESC LIMIT 1"
            ).fetchone()
        return None if row is None else str(row["error"])[:200]

    def avg_duration_by_model(self) -> dict[str, float]:
        with self._connect() as connection:
            rows = connection.execute(
                "SELECT provider, account_name, model_resolved, AVG(duration_ms) AS avg_ms"
                " FROM gateway_requests WHERE status = 'ok' AND duration_ms IS NOT NULL"
                " AND model_resolved IS NOT NULL GROUP BY provider, account_name, model_resolved"
            ).fetchall()
        return {
            f"{row['provider']}/{row['account_name']}/{row['model_resolved']}": float(row["avg_ms"])
            for row in rows
        }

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

    # ------------------------------------------------------------------
    # Hourly rollups (014): derived tables that keep the usage page <1s on
    # 55k-row ledgers. They are rebuilt incrementally from the ledger and are
    # never written by the request path.
    # ------------------------------------------------------------------
    def ensure_rollups(self, *, force: bool = False) -> None:
        with self._connect() as connection:
            self._refresh_rollups(connection, force=force)

    def rebuild_rollups(self) -> None:
        self.ensure_rollups(force=True)

    def _refresh_rollups(self, connection: sqlite3.Connection, *, force: bool = False) -> None:
        current = connection.execute(
            "SELECT COALESCE(MAX(rowid), 0) AS max_rowid, COUNT(*) AS rows FROM gateway_requests"
        ).fetchone()
        max_rowid = int(current["max_rowid"])
        rows = int(current["rows"])
        ledger_revision = _revision(connection, "ledger_revision")
        cost_revision = _revision(connection, "cost_revision")
        rollup_format = _revision(connection, "rollup_format")
        state = connection.execute(
            "SELECT last_rowid, rows, ledger_revision, cost_revision FROM usage_rollup_state WHERE id = 1"
        ).fetchone()
        if (
            not force
            and rollup_format == ROLLUP_FORMAT
            and state is not None
            and int(state["last_rowid"]) == max_rowid
            and int(state["rows"]) == rows
            and state["ledger_revision"] == ledger_revision
            and state["cost_revision"] == cost_revision
        ):
            return
        full_rebuild = (
            force
            or state is None
            or rollup_format != ROLLUP_FORMAT
            or state["cost_revision"] != cost_revision
            or rows < int(state["rows"])
        )
        if full_rebuild:
            self._rebuild_scope(connection, hour=None)
        else:
            hours = {
                row["hour"]
                for row in connection.execute(
                    "SELECT DISTINCT substr(created_at, 1, 13) AS hour"
                    " FROM gateway_requests WHERE rowid > ?",
                    (int(state["last_rowid"]),),
                )
            }
            # finish() updates an existing row in place; refresh the recent hours too.
            recent = (datetime.datetime.now() - datetime.timedelta(hours=2)).strftime(
                "%Y-%m-%dT%H:%M:%S"
            )
            hours |= {
                row["hour"]
                for row in connection.execute(
                    "SELECT DISTINCT substr(created_at, 1, 13) AS hour"
                    " FROM gateway_requests WHERE created_at >= ?",
                    (recent,),
                )
            }
            for hour in sorted(hours):
                self._rebuild_scope(connection, hour=hour)
        connection.execute(
            "INSERT INTO usage_rollup_state"
            " (id, last_rowid, rows, ledger_revision, cost_revision, built_at)"
            " VALUES (1, ?, ?, ?, ?, ?)"
            " ON CONFLICT(id) DO UPDATE SET last_rowid = excluded.last_rowid,"
            " rows = excluded.rows, ledger_revision = excluded.ledger_revision,"
            " cost_revision = excluded.cost_revision, built_at = excluded.built_at",
            (max_rowid, rows, ledger_revision, cost_revision, _now()),
        )
        connection.execute(
            "INSERT INTO usage_meta(key, value) VALUES ('rollup_format', ?)"
            " ON CONFLICT(key) DO UPDATE SET value = excluded.value",
            (ROLLUP_FORMAT,),
        )

    def _rebuild_scope(self, connection: sqlite3.Connection, *, hour: str | None) -> None:
        hour_clause = " AND substr(created_at, 1, 13) = ?" if hour else ""
        params: tuple[Any, ...] = (hour,) if hour else ()

        connection.execute(
            "DELETE FROM usage_hourly" + (" WHERE bucket_hour = ?" if hour else ""),
            params,
        )
        connection.execute(
            "INSERT INTO usage_hourly"
            " SELECT substr(created_at, 1, 13) AS bucket_hour, model_resolved, provider,"
            " account_name, client_name, source,"
            " CASE WHEN status = 'ok' THEN 1 ELSE 0 END AS ok,"
            " COUNT(*) AS requests,"
            " COALESCE(SUM(input_tokens), 0),"
            " COALESCE(SUM(output_tokens), 0),"
            " COALESCE(SUM(cached_tokens), 0),"
            " COALESCE(SUM(cache_write_tokens), 0),"
            " COALESCE(SUM(reasoning_tokens), 0),"
            " COALESCE(SUM(duration_ms), 0),"
            " COALESCE(SUM(CASE WHEN source = 'gateway' THEN output_tokens ELSE 0 END), 0),"
            " COALESCE(SUM(CASE WHEN source = 'gateway' THEN duration_ms ELSE 0 END), 0),"
            " COALESCE(SUM(cost_usd), 0),"
            " COALESCE(SUM(CASE WHEN billable = 1 AND cost_usd IS NULL THEN 1 ELSE 0 END), 0)"
            " FROM gateway_requests WHERE parent_request_id IS NULL"
            + hour_clause
            + " GROUP BY bucket_hour, model_resolved, provider, account_name, client_name, source, ok",
            params,
        )

        connection.execute(
            "DELETE FROM usage_session_hourly" + (" WHERE bucket_hour = ?" if hour else ""),
            params,
        )
        connection.execute(
            "INSERT INTO usage_session_hourly"
            " SELECT bucket_hour, session_id, client_name,"
            " COUNT(*) AS requests,"
            " COALESCE(SUM(input_tokens), 0),"
            " COALESCE(SUM(output_tokens), 0),"
            " COALESCE(SUM(cached_tokens), 0),"
            " COALESCE(SUM(cache_write_tokens), 0),"
            " COALESCE(SUM(reasoning_tokens), 0),"
            " COALESCE(SUM(duration_ms), 0),"
            " COALESCE(SUM(cost_usd), 0),"
            " MIN(created_at), MAX(created_at),"
            f" ROUND(COALESCE(SUM(CASE WHEN gap <= {SESSION_ACTIVE_GAP_SECONDS}"
            " THEN gap ELSE 0 END), 0), 3)"
            " FROM ("
            " SELECT substr(created_at, 1, 13) AS bucket_hour, session_id, client_name,"
            " created_at, input_tokens, output_tokens, cached_tokens, cache_write_tokens,"
            " reasoning_tokens, duration_ms, cost_usd,"
            " (julianday(created_at) - julianday(LAG(created_at) OVER ("
            " PARTITION BY session_id, client_name, substr(created_at, 1, 13)"
            " ORDER BY created_at))) * 86400 AS gap"
            " FROM gateway_requests WHERE parent_request_id IS NULL AND source = 'session'"
            " AND session_id IS NOT NULL"
            + hour_clause
            + ")"
            " GROUP BY bucket_hour, session_id, client_name",
            params,
        )

        # Model breakdown is day-granular: the sessions page uses day-aligned
        # ranges, and this keeps the table small and cheap to group.
        if hour:
            day = hour[:10]
            connection.execute(
                "DELETE FROM usage_session_model_daily WHERE bucket_day = ?", (day,)
            )
            day_params: tuple[Any, ...] = (day,)
            day_clause = " AND substr(created_at, 1, 10) = ?"
        else:
            connection.execute("DELETE FROM usage_session_model_daily")
            day_params = ()
            day_clause = ""
        connection.execute(
            "INSERT INTO usage_session_model_daily (bucket_day, session_id, client_name,"
            " model_resolved, provider, account_name, requests, input_tokens, output_tokens,"
            " cached_tokens, cache_write_tokens, reasoning_tokens, duration_ms, cost_usd,"
            " unpriced_requests, first_at, last_at)"
            " SELECT substr(created_at, 1, 10) AS bucket_day, session_id, client_name,"
            " model_resolved, provider, account_name,"
            " COUNT(*) AS requests,"
            " COALESCE(SUM(input_tokens), 0),"
            " COALESCE(SUM(output_tokens), 0),"
            " COALESCE(SUM(cached_tokens), 0),"
            " COALESCE(SUM(cache_write_tokens), 0),"
            " COALESCE(SUM(reasoning_tokens), 0),"
            " COALESCE(SUM(duration_ms), 0),"
            " COALESCE(SUM(cost_usd), 0),"
            " COALESCE(SUM(CASE WHEN billable = 1 AND cost_usd IS NULL THEN 1 ELSE 0 END), 0),"
            " MIN(created_at), MAX(created_at)"
            " FROM gateway_requests WHERE parent_request_id IS NULL AND source = 'session'"
            " AND session_id IS NOT NULL"
            + day_clause
            + " GROUP BY bucket_day, session_id, client_name, model_resolved, provider, account_name",
            day_params,
        )


    def usage_report(
        self,
        *,
        start: str | None = None,
        end: str | None = None,
        status: str | None = None,
        search: str | None = None,
        agent: str | None = None,
        model: str | None = None,
        provider: str | None = None,
        protocol: str | None = None,
        tenant_id: str | None = None,
        key_id: str | None = None,
        timezone: str | None = None,
    ) -> dict[str, Any]:
        """Rollup-backed usage report; falls back for search/special statuses and new filters."""
        if (
            search
            or protocol
            or tenant_id
            or key_id
            or status not in (None, "failed")
            or not _range_aligned(start, end, unit="hour")
        ):
            return _shifted(
                _quantize_costs(
                    self._usage_report_raw(
                        start=start, end=end, status=status, search=search, agent=agent,
                        model=model, provider=provider, protocol=protocol,
                        tenant_id=tenant_id, key_id=key_id,
                    )
                ),
                timezone,
            )
        self.ensure_rollups()
        return _shifted(
            _quantize_costs(
                self._usage_report_rollup(
                    start=start, end=end, status=status, agent=agent, model=model,
                    provider=provider,
                )
            ),
            timezone,
        )

    def _usage_report_rollup(
        self,
        *,
        start: str | None,
        end: str | None,
        status: str | None,
        agent: str | None,
        model: str | None,
        provider: str | None = None,
    ) -> dict[str, Any]:
        def clauses(*, with_agent_model: bool, with_range: bool = True) -> tuple[list[str], list[Any]]:
            result: list[str] = []
            values: list[Any] = []
            if with_range and start:
                result.append("bucket_hour >= ?")
                values.append(start[:13])
            if with_range and end:
                result.append("bucket_hour <= ?")
                values.append(end[:13])
            if status == "failed":
                result.append("ok = 0")
            if with_agent_model and agent:
                result.append("client_name = ?")
                values.append(agent)
            if with_agent_model and model:
                result.append("model_resolved = ?")
                values.append(model)
            if with_agent_model and provider:
                result.append("provider = ?")
                values.append(provider)
            return result, values

        where, values = clauses(with_agent_model=True)
        where_sql = (" WHERE " + " AND ".join(where)) if where else ""
        base_where, base_values = clauses(with_agent_model=False)
        base_sql = (" WHERE " + " AND ".join(base_where)) if base_where else ""
        heat_where, heat_values = clauses(with_agent_model=True, with_range=False)
        heat_where.append("substr(bucket_hour, 1, 10) >= date('now', '-370 day')")
        heat_sql = " WHERE " + " AND ".join(heat_where)

        total_expr = "SUM(input_tokens + output_tokens + cached_tokens + cache_write_tokens)"
        with self._connect() as connection:
            summary = connection.execute(
                "SELECT COALESCE(SUM(requests), 0) AS requests,"
                " COALESCE(SUM(input_tokens), 0) AS input_tokens,"
                " COALESCE(SUM(output_tokens), 0) AS output_tokens,"
                " COALESCE(SUM(cached_tokens), 0) AS cached_tokens,"
                " COALESCE(SUM(cache_write_tokens), 0) AS cache_write_tokens,"
                " COALESCE(SUM(reasoning_tokens), 0) AS reasoning_tokens,"
                " COALESCE(SUM(cost_usd), 0) AS cost_usd,"
                " COALESCE(SUM(CASE WHEN source = 'gateway' THEN gateway_output_tokens ELSE 0 END), 0)"
                " AS timed_output_tokens,"
                " COALESCE(SUM(CASE WHEN source = 'gateway' THEN duration_ms ELSE 0 END), 0)"
                " AS duration_ms,"
                " COALESCE(SUM(CASE WHEN source = 'session' THEN requests ELSE 0 END), 0)"
                " AS session_requests,"
                " COALESCE(SUM(CASE WHEN source = 'gateway' THEN requests ELSE 0 END), 0)"
                " AS gateway_requests,"
                " COALESCE(SUM(unpriced_requests), 0) AS unpriced_requests"
                f" FROM usage_hourly{where_sql}",
                values,
            ).fetchone()
            hourly_rows = connection.execute(
                "SELECT bucket_hour AS bucket,"
                " COALESCE(SUM(requests), 0) AS requests,"
                f" COALESCE({total_expr}, 0) AS total_tokens,"
                " COALESCE(SUM(output_tokens), 0) AS output_tokens,"
                " COALESCE(SUM(cached_tokens), 0) AS cached_tokens,"
                " COALESCE(SUM(duration_ms), 0) AS duration_ms,"
                " COALESCE(SUM(cost_usd), 0) AS cost_usd"
                f" FROM usage_hourly{where_sql} GROUP BY bucket_hour ORDER BY bucket_hour",
                values,
            ).fetchall()
            series_rows = connection.execute(
                "SELECT bucket_hour AS bucket, model_resolved, provider, client_name,"
                " COALESCE(SUM(requests), 0) AS requests,"
                f" COALESCE({total_expr}, 0) AS total_tokens,"
                " COALESCE(SUM(input_tokens), 0) AS input_tokens,"
                " COALESCE(SUM(output_tokens), 0) AS output_tokens,"
                " COALESCE(SUM(cached_tokens), 0) AS cached_tokens,"
                " COALESCE(SUM(duration_ms), 0) AS duration_ms,"
                " COALESCE(SUM(gateway_output_tokens), 0) AS gateway_output_tokens,"
                " COALESCE(SUM(gateway_duration_ms), 0) AS gateway_duration_ms,"
                " COALESCE(SUM(cost_usd), 0) AS cost_usd"
                f" FROM usage_hourly{where_sql}"
                " GROUP BY bucket_hour, model_resolved, provider, client_name"
                " ORDER BY bucket_hour",
                values,
            ).fetchall()
            heat_rows = connection.execute(
                "SELECT substr(bucket_hour, 1, 10) AS bucket,"
                " COALESCE(SUM(requests), 0) AS requests,"
                f" COALESCE({total_expr}, 0) AS total_tokens,"
                " COALESCE(SUM(cached_tokens), 0) AS cached_tokens,"
                " COALESCE(SUM(cost_usd), 0) AS cost_usd"
                f" FROM usage_hourly{heat_sql} GROUP BY bucket ORDER BY bucket",
                heat_values,
            ).fetchall()
            breakdown_rows = connection.execute(
                "SELECT model_resolved, provider, account_name, client_name,"
                " COALESCE(SUM(requests), 0) AS requests,"
                f" COALESCE({total_expr}, 0) AS total_tokens,"
                " COALESCE(SUM(cached_tokens), 0) AS cached_tokens,"
                " COALESCE(SUM(cost_usd), 0) AS cost_usd"
                f" FROM usage_hourly{where_sql}"
                " GROUP BY model_resolved, provider, account_name, client_name"
                " ORDER BY total_tokens DESC LIMIT 50",
                values,
            ).fetchall()
            filter_agents = connection.execute(
                "SELECT DISTINCT client_name FROM usage_hourly"
                f"{base_sql}" + (" AND" if base_sql else " WHERE") + " client_name IS NOT NULL"
                " AND client_name != '' ORDER BY client_name",
                base_values,
            ).fetchall()
            filter_models = connection.execute(
                "SELECT DISTINCT model_resolved FROM usage_hourly"
                f"{base_sql}" + (" AND" if base_sql else " WHERE") + " model_resolved IS NOT NULL"
                " AND model_resolved != '' ORDER BY model_resolved",
                base_values,
            ).fetchall()

        hourly = [dict(row) for row in hourly_rows]
        daily_map: dict[str, dict[str, Any]] = {}
        for row in hourly:
            bucket = daily_map.setdefault(
                row["bucket"][:10],
                {
                    "bucket": row["bucket"][:10],
                    "requests": 0,
                    "total_tokens": 0,
                    "output_tokens": 0,
                    "cached_tokens": 0,
                    "duration_ms": 0,
                    "cost_usd": 0.0,
                },
            )
            for key in ("requests", "total_tokens", "output_tokens", "cached_tokens", "duration_ms"):
                bucket[key] += int(row[key])
            bucket["cost_usd"] += float(row["cost_usd"] or 0)
        daily = [daily_map[key] for key in sorted(daily_map)]

        daily_series_map: dict[tuple[str, str, str, str], dict[str, Any]] = {}
        for row in series_rows:
            day = row["bucket"][:10]
            key = (day, row["model_resolved"], row["provider"], row["client_name"])
            bucket = daily_series_map.setdefault(
                key,
                {
                    "bucket": day,
                    "model_resolved": row["model_resolved"],
                    "provider": row["provider"],
                    "client_name": row["client_name"],
                    "requests": 0,
                    "total_tokens": 0,
                    "input_tokens": 0,
                    "output_tokens": 0,
                    "cached_tokens": 0,
                    "duration_ms": 0,
                    "gateway_output_tokens": 0,
                    "gateway_duration_ms": 0,
                    "cost_usd": 0.0,
                },
            )
            for field in (
                "requests",
                "total_tokens",
                "input_tokens",
                "output_tokens",
                "cached_tokens",
                "duration_ms",
                "gateway_output_tokens",
                "gateway_duration_ms",
            ):
                bucket[field] += int(row[field])
            bucket["cost_usd"] += float(row["cost_usd"] or 0)
        daily_series = [
            daily_series_map[key]
            for key in sorted(daily_series_map, key=lambda key: (key[0], key[1] or "", key[2] or "", key[3] or ""))
        ]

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
            "hourly": hourly,
            "daily": daily,
            "heatmap": [dict(row) for row in heat_rows],
            "daily_series": daily_series,
            "hourly_series": [dict(row) for row in series_rows],
            "breakdown": [dict(row) for row in breakdown_rows],
            "filters": {
                "agents": [row["client_name"] for row in filter_agents],
                "models": [row["model_resolved"] for row in filter_models],
            },
        }

    def _usage_report_raw(
        self,
        *,
        start: str | None = None,
        end: str | None = None,
        status: str | None = None,
        search: str | None = None,
        agent: str | None = None,
        model: str | None = None,
        provider: str | None = None,
        protocol: str | None = None,
        tenant_id: str | None = None,
        key_id: str | None = None,
    ) -> dict[str, Any]:
        spec = FilterSpec(
            start=start,
            end=end,
            status=status,
            search=search,
            agent=agent,
            model=model,
            provider=provider,
            protocol=protocol,
            tenant_id=tenant_id,
            key_id=key_id,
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
                    " COALESCE(SUM(CASE WHEN source = 'gateway' THEN output_tokens ELSE 0 END), 0)"
                    " AS gateway_output_tokens,"
                    " COALESCE(SUM(CASE WHEN source = 'gateway' THEN duration_ms ELSE 0 END), 0)"
                    " AS gateway_duration_ms,"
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
        hourly_series = [dict(row) for row in grouped_series("substr(created_at, 1, 13)")]

        # Derive the other two views from the hourly series instead of scanning
        # the ledger again (55k rows: two fewer full aggregations).
        daily_map: dict[str, dict[str, Any]] = {}
        daily_series_map: dict[tuple[str, str, str, str], dict[str, Any]] = {}
        for row in hourly_series:
            day = row["bucket"][:10]
            bucket = daily_map.setdefault(
                day,
                {
                    "bucket": day,
                    "requests": 0,
                    "total_tokens": 0,
                    "output_tokens": 0,
                    "cached_tokens": 0,
                    "duration_ms": 0,
                    "cost_usd": 0.0,
                },
            )
            for key in ("requests", "total_tokens", "output_tokens", "cached_tokens", "duration_ms"):
                bucket[key] += int(row[key])
            bucket["cost_usd"] += float(row["cost_usd"] or 0)

            series_key = (day, row["model_resolved"], row["provider"], row["client_name"])
            series = daily_series_map.setdefault(
                series_key,
                {
                    "bucket": day,
                    "model_resolved": row["model_resolved"],
                    "provider": row["provider"],
                    "client_name": row["client_name"],
                    "requests": 0,
                    "total_tokens": 0,
                    "input_tokens": 0,
                    "output_tokens": 0,
                    "cached_tokens": 0,
                    "duration_ms": 0,
                    "gateway_output_tokens": 0,
                    "gateway_duration_ms": 0,
                    "cost_usd": 0.0,
                },
            )
            for key in (
                "requests",
                "total_tokens",
                "input_tokens",
                "output_tokens",
                "cached_tokens",
                "duration_ms",
                "gateway_output_tokens",
                "gateway_duration_ms",
            ):
                series[key] += int(row[key])
            series["cost_usd"] += float(row["cost_usd"] or 0)

        hourly = aggregate("substr(created_at, 1, 13)")
        daily = [daily_map[key] for key in sorted(daily_map)]
        daily_series = [
            daily_series_map[key]
            for key in sorted(daily_series_map, key=lambda key: (key[0], key[1] or "", key[2] or "", key[3] or ""))
        ]

        total_in = int(summary["input_tokens"])
        cached = int(summary["cached_tokens"])
        report = {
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
            "hourly": hourly,
            "daily": daily,
            "heatmap": [dict(row) for row in heat_rows],
            "daily_series": daily_series,
            "hourly_series": hourly_series,
            "breakdown": [dict(row) for row in breakdown_rows],
            "filters": {
                "agents": [row["client_name"] for row in filter_agents],
                "models": [row["model_resolved"] for row in filter_models],
            },
        }
        return _quantize_costs(report)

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
            if updates:
                _bump_revision(connection, "cost_revision")
            return len(updates)

    def context_usage(
        self, *, start: str | None = None, end: str | None = None, provider: str | None = None
    ) -> list[dict[str, Any]]:
        clauses = ["parent_request_id IS NULL", "source = 'session'"]
        values: list[Any] = []
        if start:
            clauses.append("created_at >= ?")
            values.append(start)
        if end:
            clauses.append("created_at <= ?")
            values.append(end)
        if provider:
            clauses.append("provider = ?")
            values.append(provider)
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
        provider: str | None = None,
    ) -> dict[str, Any]:
        """Rollup-backed per-session report (014)."""
        if not _range_aligned(start, end, unit="day"):
            return _quantize_costs(
                self._session_usage_report_raw(start=start, end=end, model=model, provider=provider)
            )
        self.ensure_rollups()
        return _quantize_costs(
            self._session_usage_report_rollup(start=start, end=end, model=model, provider=provider)
        )

    def _session_usage_report_rollup(
        self,
        *,
        start: str | None,
        end: str | None,
        model: str | None,
        provider: str | None = None,
    ) -> dict[str, Any]:
        hour_clauses: list[str] = []
        hour_values: list[Any] = []
        day_clauses: list[str] = []
        day_values: list[Any] = []
        if start:
            hour_clauses.append("bucket_hour >= ?")
            hour_values.append(start[:13])
            day_clauses.append("bucket_day >= ?")
            day_values.append(start[:10])
        if end:
            hour_clauses.append("bucket_hour <= ?")
            hour_values.append(end[:13])
            day_clauses.append("bucket_day <= ?")
            day_values.append(end[:10])
        if model:
            # Sessions are restricted to those that used the model in range.
            session_filter = (
                "session_id IN (SELECT session_id FROM usage_session_model_daily"
                + (" WHERE " + " AND ".join(day_clauses) if day_clauses else "")
                + (" AND " if day_clauses else " WHERE ")
                + "model_resolved = ?)"
            )
            hour_clauses.append(session_filter)
            hour_values.extend(day_values)
            hour_values.append(model)
            day_clauses.append("model_resolved = ?")
            day_values.append(model)

        if provider:
            provider_filter = (
                "session_id IN (SELECT session_id FROM usage_session_model_daily"
                + (" WHERE " + " AND ".join(day_clauses) if day_clauses else " WHERE 1=1")
                + " AND provider = ?)"
            )
            hour_clauses.append(provider_filter)
            hour_values.extend(day_values)
            hour_values.append(provider)
            day_clauses.append("provider = ?")
            day_values.append(provider)
        hour_where = (" WHERE " + " AND ".join(hour_clauses)) if hour_clauses else ""
        day_where = (" WHERE " + " AND ".join(day_clauses)) if day_clauses else ""

        with self._connect() as connection:
            rows = connection.execute(
                "SELECT session_id, client_name AS agent, model_resolved, provider, account_name,"
                " COALESCE(SUM(requests), 0) AS requests,"
                " COALESCE(SUM(input_tokens), 0) AS input_tokens,"
                " COALESCE(SUM(output_tokens), 0) AS output_tokens,"
                " COALESCE(SUM(cached_tokens), 0) AS cached_tokens,"
                " COALESCE(SUM(cache_write_tokens), 0) AS cache_write_tokens,"
                " COALESCE(SUM(reasoning_tokens), 0) AS reasoning_tokens,"
                " COALESCE(SUM(cost_usd), 0) AS cost_usd,"
                " COALESCE(SUM(unpriced_requests), 0) AS unpriced_requests,"
                " COALESCE(SUM(duration_ms), 0) AS duration_ms,"
                " MIN(first_at) AS started_at, MAX(last_at) AS finished_at"
                f" FROM usage_session_model_daily{day_where}"
                " GROUP BY session_id, client_name, model_resolved, provider, account_name",
                day_values,
            ).fetchall()
            session_daily = connection.execute(
                "SELECT session_id, client_name AS agent, substr(bucket_hour, 1, 10) AS day,"
                " COALESCE(SUM(requests), 0) AS requests,"
                " COALESCE(SUM(input_tokens), 0) AS input_tokens,"
                " COALESCE(SUM(output_tokens), 0) AS output_tokens,"
                " COALESCE(SUM(cached_tokens), 0) AS cached_tokens,"
                " COALESCE(SUM(cache_write_tokens), 0) AS cache_write_tokens,"
                " COALESCE(SUM(cost_usd), 0) AS cost_usd,"
                " COALESCE(SUM(duration_ms), 0) AS duration_ms"
                f" FROM usage_session_hourly{hour_where}"
                " GROUP BY session_id, client_name, day",
                hour_values,
            ).fetchall()
            session_hourly = connection.execute(
                "SELECT session_id, client_name AS agent,"
                " strftime('%w', substr(bucket_hour, 1, 10)) AS weekday,"
                " CAST(substr(bucket_hour, 12, 2) AS INTEGER) AS hour,"
                " COALESCE(SUM(requests), 0) AS requests,"
                " COALESCE(SUM(input_tokens + output_tokens + cached_tokens + cache_write_tokens), 0)"
                " AS total_tokens"
                f" FROM usage_session_hourly{hour_where}"
                " GROUP BY session_id, client_name, weekday, hour",
                hour_values,
            ).fetchall()
            session_active = connection.execute(
                "WITH ordered AS ("
                " SELECT session_id, client_name, bucket_hour, active_within,"
                " (julianday(first_at) - julianday(LAG(last_at) OVER ("
                " PARTITION BY session_id, client_name ORDER BY bucket_hour))) * 86400 AS gap"
                f" FROM usage_session_hourly{hour_where}"
                " )"
                " SELECT session_id, client_name,"
                f" ROUND(COALESCE(SUM(active_within), 0) + COALESCE(SUM(CASE WHEN gap <= {SESSION_ACTIVE_GAP_SECONDS}"
                f" THEN gap ELSE 0 END), 0), 3) AS active_seconds"
                " FROM ordered GROUP BY session_id, client_name",
                hour_values,
            ).fetchall()

        return {
            "session_rows": [dict(row) for row in rows],
            "session_daily": [dict(row) for row in session_daily],
            "session_hourly": [dict(row) for row in session_hourly],
            "session_active": [dict(row) for row in session_active],
        }


    def _session_usage_report_raw(
        self,
        *,
        start: str | None = None,
        end: str | None = None,
        model: str | None = None,
        provider: str | None = None,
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
        if provider:
            clauses.append("provider = ?")
            values.append(provider)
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
                " COALESCE(SUM(CASE WHEN billable = 1 AND cost_usd IS NULL THEN 1 ELSE 0 END), 0)"
                " AS unpriced_requests,"
                " COALESCE(SUM(duration_ms), 0) AS duration_ms,"
                " MIN(created_at) AS started_at, MAX(created_at) AS finished_at"
                f" FROM gateway_requests{where}"
                " GROUP BY session_id, client_name, model_resolved, provider, account_name",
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
        report = {
            "session_rows": [dict(row) for row in rows],
            "session_daily": [dict(row) for row in session_daily],
            "session_hourly": [dict(row) for row in session_hourly],
            "session_active": [dict(row) for row in session_active],
        }
        return _quantize_costs(report)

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
            inserted = int(connection.total_changes - before)
            if inserted:
                _bump_revision(connection, "ledger_revision")
            return inserted

    def query_requests(
        self,
        *,
        start: str | None = None,
        end: str | None = None,
        status: str | None = None,
        search: str | None = None,
        agent: str | None = None,
        model: str | None = None,
        provider: str | None = None,
        protocol: str | None = None,
        tenant_id: str | None = None,
        key_id: str | None = None,
        sort: str | None = None,
        order: str = "desc",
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
            provider=provider,
            protocol=protocol,
            tenant_id=tenant_id,
            key_id=key_id,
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
            sort_columns = {
                "time": "created_at",
                "cost": "cost_usd",
                "duration": "duration_ms",
                "input": "input_tokens",
                "output": "output_tokens",
                "provider": "provider",
                "model": "model_resolved",
            }
            column = sort_columns.get(sort or "time", "created_at")
            direction = "ASC" if str(order).lower() == "asc" else "DESC"
            rows = connection.execute(
                "SELECT * FROM gateway_requests"
                f"{where} ORDER BY {column} {direction}, rowid {direction} LIMIT ? OFFSET ?",
                (*values, limit, offset),
            ).fetchall()
        total = int(summary["requests"])
        input_tokens = int(summary["input_tokens"])
        cached_tokens = int(summary["cached_tokens"])
        page = {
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
                "timed_output_tokens": int(summary["timed_output_tokens"] or 0),
                "session_requests": int(summary["session_requests"] or 0),
                "gateway_requests": int(summary["gateway_requests"] or 0),
                "cache_hit_rate": (
                    cached_tokens / (input_tokens + cached_tokens) * 100
                    if input_tokens + cached_tokens
                    else 0
                ),
            },
        }
        return _quantize_costs(page)

    def account_health(self) -> list[dict[str, Any]]:
        cutoff = (
            datetime.datetime.now(datetime.UTC)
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
        """Rollup-backed overview (014): totals and breakdowns come from usage_hourly.

        `contexts` still reads the ledger because context-window averages/maxima
        are not part of the hourly rollup (that query only touches rows with a
        recorded context_window, so it stays cheap).
        """
        self.ensure_rollups()
        with self._connect() as connection:
            totals = connection.execute(
                "SELECT COALESCE(SUM(requests), 0) AS requests,"
                " COALESCE(SUM(input_tokens), 0) AS input_tokens,"
                " COALESCE(SUM(output_tokens), 0) AS output_tokens,"
                " COALESCE(SUM(cached_tokens), 0) AS cached_tokens,"
                " COALESCE(SUM(cache_write_tokens), 0) AS cache_write_tokens,"
                " COALESCE(SUM(reasoning_tokens), 0) AS reasoning_tokens,"
                " COALESCE(SUM(cost_usd), 0) AS cost_usd,"
                " COALESCE(SUM(unpriced_requests), 0) AS unpriced_requests"
                " FROM usage_hourly"
            ).fetchone()
            by_account = connection.execute(
                "SELECT provider, account_name,"
                " COALESCE(SUM(input_tokens), 0) AS input_tokens,"
                " COALESCE(SUM(output_tokens), 0) AS output_tokens,"
                " COALESCE(SUM(input_tokens + output_tokens + cached_tokens + cache_write_tokens), 0)"
                " AS total_tokens,"
                " COALESCE(SUM(cached_tokens), 0) AS cached_tokens,"
                " COALESCE(SUM(reasoning_tokens), 0) AS reasoning_tokens,"
                " COALESCE(SUM(cost_usd), 0) AS cost_usd,"
                " COALESCE(SUM(requests), 0) AS requests"
                " FROM usage_hourly WHERE ok = 1 AND provider IS NOT NULL"
                " GROUP BY provider, account_name ORDER BY total_tokens DESC"
            ).fetchall()
            by_provider = connection.execute(
                "SELECT provider,"
                " COALESCE(SUM(input_tokens), 0) AS input_tokens,"
                " COALESCE(SUM(output_tokens), 0) AS output_tokens,"
                " COALESCE(SUM(input_tokens + output_tokens + cached_tokens + cache_write_tokens), 0)"
                " AS total_tokens,"
                " COALESCE(SUM(cached_tokens), 0) AS cached_tokens,"
                " COALESCE(SUM(reasoning_tokens), 0) AS reasoning_tokens,"
                " COALESCE(SUM(cost_usd), 0) AS cost_usd,"
                " COALESCE(SUM(requests), 0) AS requests"
                " FROM usage_hourly WHERE ok = 1 AND provider IS NOT NULL"
                " GROUP BY provider ORDER BY total_tokens DESC"
            ).fetchall()
            by_client = connection.execute(
                "SELECT COALESCE(client_name, 'unknown') AS client_name,"
                " COALESCE(SUM(input_tokens), 0) AS input_tokens,"
                " COALESCE(SUM(output_tokens), 0) AS output_tokens,"
                " COALESCE(SUM(input_tokens + output_tokens + cached_tokens + cache_write_tokens), 0)"
                " AS total_tokens,"
                " COALESCE(SUM(cached_tokens), 0) AS cached_tokens,"
                " COALESCE(SUM(reasoning_tokens), 0) AS reasoning_tokens,"
                " COALESCE(SUM(cost_usd), 0) AS cost_usd,"
                " COALESCE(SUM(requests), 0) AS requests"
                " FROM usage_hourly WHERE ok = 1"
                " GROUP BY COALESCE(client_name, 'unknown') ORDER BY total_tokens DESC"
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

        input_tokens = int(totals["input_tokens"])
        cached_tokens = int(totals["cached_tokens"])
        summary = {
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
        return _quantize_costs(summary)

    def _usage_summary_raw(self) -> dict[str, Any]:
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
        summary = {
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

        return _quantize_costs(summary)
    CSV_COLUMNS = (
        "id", "created_at", "finished_at", "model_requested", "model_resolved",
        "provider", "account_name", "client_name", "session_id", "turn_id",
        "agent_run_id", "parent_request_id", "attempt", "billable", "stream",
        "status", "http_status", "duration_ms", "ttft_ms", "reasoning_effort",
        "input_tokens", "output_tokens", "cached_tokens", "cache_write_tokens",
        "reasoning_tokens", "source", "context_window", "total_tokens",
        "cost_usd", "cost_currency", "error", "protocol", "usage_estimated",
        "tenant_id", "key_id",
    )

    # (csv column, kind) in export order; kinds drive the SQL formatting below.
    CSV_FIELDS: tuple[tuple[str, str], ...] = (
        ("id", "text"),
        ("created_at", "text"),
        ("finished_at", "text"),
        ("model_requested", "text"),
        ("model_resolved", "text"),
        ("provider", "text"),
        ("account_name", "text"),
        ("client_name", "text"),
        ("session_id", "text"),
        ("turn_id", "text"),
        ("agent_run_id", "text"),
        ("parent_request_id", "text"),
        ("attempt", "int"),
        ("billable", "int"),
        ("stream", "bool"),
        ("status", "text"),
        ("http_status", "int"),
        ("duration_ms", "int"),
        ("ttft_ms", "int"),
        ("reasoning_effort", "text"),
        ("input_tokens", "int"),
        ("output_tokens", "int"),
        ("cached_tokens", "int"),
        ("cache_write_tokens", "int"),
        ("reasoning_tokens", "int"),
        ("source", "text"),
        ("context_window", "int"),
        ("total_tokens", "total"),
        ("cost_usd", "number"),
        ("cost_currency", "text"),
        ("error", "text"),
        ("protocol", "text"),
        ("usage_estimated", "int"),
        ("tenant_id", "text"),
        ("key_id", "text"),
    )

    def export_csv_chunks(
        self,
        *,
        limit: int = 500000,
        chunk_rows: int = 10000,
        start: str | None = None,
        end: str | None = None,
        status: str | None = None,
        search: str | None = None,
        agent: str | None = None,
        model: str | None = None,
        provider: str | None = None,
        account_name: str | None = None,
        client_name: str | None = None,
        protocol: str | None = None,
        tenant_id: str | None = None,
        key_id: str | None = None,
    ) -> Iterator[str]:
        """Stream the CSV as pre-formatted rows.

        SQLite builds each CSV line (quoting included), so the request path does
        no per-cell Python work and can stream 55k rows in ~1s instead of ~3.5s.
        """
        spec = FilterSpec(
            start=start, end=end, status=status, search=search, agent=agent, model=model,
            provider=provider, protocol=protocol, tenant_id=tenant_id, key_id=key_id,
        )
        clauses, values = spec.clauses()
        for column, value in (
            ("account_name", account_name),
            ("client_name", client_name),
        ):
            if value:
                clauses.append(f"{column} = ?")
                values.append(value)
        where = f" WHERE {' AND '.join(clauses)}"
        capped = max(1, min(limit, 500000))

        select = " || ',' || ".join(
            _csv_field_sql(name, kind) for name, kind in self.CSV_FIELDS
        ) + " || char(13) || char(10)"
        yield ",".join(self.CSV_COLUMNS) + "\r\n"
        with self._connect() as connection:
            cursor = connection.execute(
                f"SELECT {select} FROM gateway_requests{where}"
                " ORDER BY created_at DESC, rowid DESC LIMIT ?",
                (*values, capped),
            )
            while True:
                batch = cursor.fetchmany(chunk_rows)
                if not batch:
                    break
                yield "".join(row[0] for row in batch)

    def export_csv(self, **kwargs: Any) -> str:
        """Blocking variant kept for tests/CLI callers."""
        return "".join(self.export_csv_chunks(**kwargs))

    def count_export_rows(self, **filters: Any) -> int:
        spec = FilterSpec(
            start=filters.get("start"),
            end=filters.get("end"),
            status=filters.get("status"),
            search=filters.get("search"),
            agent=filters.get("agent"),
            model=filters.get("model"),
            provider=filters.get("provider"),
            protocol=filters.get("protocol"),
            tenant_id=filters.get("tenant_id"),
            key_id=filters.get("key_id"),
        )
        clauses, values = spec.clauses()
        for column in ("account_name", "client_name"):
            value = filters.get(column)
            if value:
                clauses.append(f"{column} = ?")
                values.append(value)
        where = f" WHERE {' AND '.join(clauses)}"
        with self._connect() as connection:
            return int(
                connection.execute(
                    f"SELECT COUNT(*) FROM gateway_requests{where}", values
                ).fetchone()[0]
            )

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
    value["usage_estimated"] = bool(value.get("usage_estimated"))
    value["protocol"] = value.get("protocol")
    value["tenant_id"] = value.get("tenant_id")
    value["key_id"] = value.get("key_id")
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


def _bump_revision(connection: sqlite3.Connection, key: str) -> None:
    """Monotonic counters that tell rollups when derived data changed."""
    connection.execute(
        "INSERT INTO usage_meta(key, value) VALUES (?, '1')"
        " ON CONFLICT(key) DO UPDATE SET value = CAST(value AS INTEGER) + 1",
        (key,),
    )


def _revision(connection: sqlite3.Connection, key: str) -> str:
    row = connection.execute(
        "SELECT value FROM usage_meta WHERE key = ?", (key,)
    ).fetchone()
    return str(row["value"]) if row else "0"


def _range_aligned(start: str | None, end: str | None, *, unit: str) -> bool:
    """Rollups include whole buckets, so partially covered buckets must use raw rows."""
    def parse(value: str) -> datetime.datetime | None:
        try:
            return datetime.datetime.fromisoformat(value)
        except ValueError:
            return None

    started = parse(start) if start else None
    finished = parse(end) if end else None
    if start and (started is None or started.minute or started.second or started.microsecond):
        return False
    if end and finished is not None and unit == "hour" and (
        finished.minute, finished.second
    ) != (59, 59):
        return False
    return not (
        end
        and finished is not None
        and unit == "day"
        and (finished.hour, finished.minute, finished.second) != (23, 59, 59)
    )


def _csv_field_sql(name: str, kind: str) -> str:
    """One CSV cell as SQL, with RFC4180 quoting and NULL -> empty."""
    if kind == "bool":
        return f"CASE WHEN {name} THEN '1' ELSE '0' END"
    if kind == "total":
        return f"COALESCE(CAST({TOTAL_TOKENS_SQL} AS TEXT), '')"
    if kind in {"int", "number"}:
        return f"COALESCE(CAST({name} AS TEXT), '')"
    value = f"COALESCE({name}, '')"
    return (
        f"CASE WHEN instr({value}, ',') > 0 OR instr({value}, '\"') > 0"
        f" OR instr({value}, char(10)) > 0 OR instr({value}, char(13)) > 0"
        f" THEN '\"' || replace({value}, '\"', '\"\"') || '\"' ELSE {value} END"
    )


def _shifted(report: dict[str, Any], timezone: str | None) -> dict[str, Any]:
    if not timezone:
        return report
    from model_platform.timezone_buckets import shift_report

    return shift_report(report, timezone)


def _quantize_costs(report: dict[str, Any]) -> dict[str, Any]:
    """Round money to 1e-6 so pre-aggregated and row-by-row sums agree exactly.

    Floating point addition is order dependent; the rollup adds bucket totals
    while the raw path adds every row, so 55k small costs differ in the last
    bits. Rounding below display precision (4 decimals) makes both paths equal.
    """
    def fix(row: dict[str, Any]) -> None:
        if row.get("cost_usd") is not None:
            row["cost_usd"] = round(float(row["cost_usd"]), 6)

    for key in ("summary", "summary_row"):
        if isinstance(report.get(key), dict) and "cost_usd" in report[key]:
            fix(report[key])
    for section in (
        "hourly",
        "daily",
        "heatmap",
        "daily_series",
        "hourly_series",
        "breakdown",
        "models",
        "session_rows",
        "session_daily",
        "session_hourly",
        "session_active",
    ):
        rows = report.get(section)
        if isinstance(rows, list):
            for row in rows:
                if isinstance(row, dict):
                    fix(row)
    return report


@dataclass(frozen=True)
class FilterSpec:
    """The one set of usage filters every surface (list/report/heatmap/CSV) shares."""

    start: str | None = None
    end: str | None = None
    status: str | None = None
    search: str | None = None
    agent: str | None = None
    model: str | None = None
    provider: str | None = None
    protocol: str | None = None
    tenant_id: str | None = None
    key_id: str | None = None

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
        if self.provider:
            clauses.append("provider = ?")
            values.append(self.provider)
        if self.protocol:
            clauses.append("protocol = ?")
            values.append(self.protocol)
        if self.tenant_id:
            clauses.append("tenant_id = ?")
            values.append(self.tenant_id)
        if self.key_id:
            clauses.append("key_id = ?")
            values.append(self.key_id)
        return clauses, values

    def build(self) -> tuple[str, list[Any]]:
        clauses, values = self.clauses()
        return " WHERE " + " AND ".join(clauses), values

    def without_agent_model(self) -> FilterSpec:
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
