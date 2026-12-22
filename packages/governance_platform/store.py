"""SQLite storage for plans, quota accounting, rate leases and governance config (019)."""

from __future__ import annotations

import contextlib
import datetime
import json
import sqlite3
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

from storage.sqlite import connect

DEFAULT_CONFIG: dict[str, Any] = {
    "quota_alert_thresholds": [80, 100],
    "stale_lease_seconds": 900,
}

_SCHEMA = """
CREATE TABLE IF NOT EXISTS plans (
  id TEXT PRIMARY KEY,
  code TEXT NOT NULL UNIQUE,
  name TEXT NOT NULL,
  description TEXT NOT NULL DEFAULT '',
  status TEXT NOT NULL DEFAULT 'active',
  is_default INTEGER NOT NULL DEFAULT 0,
  allowed_models TEXT NOT NULL DEFAULT '[]',
  monthly_requests INTEGER,
  monthly_tokens INTEGER,
  monthly_cost_micros INTEGER,
  rpm INTEGER,
  tpm INTEGER,
  max_concurrency INTEGER,
  model_rate_limits TEXT NOT NULL DEFAULT '[]',
  overage_mode TEXT NOT NULL DEFAULT 'block',
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL,
  created_by_member_id TEXT,
  updated_by_member_id TEXT,
  archived_at TEXT
);
CREATE UNIQUE INDEX IF NOT EXISTS idx_plans_single_default
  ON plans(is_default) WHERE is_default = 1;
CREATE TABLE IF NOT EXISTS tenant_plan_assignments (
  id TEXT PRIMARY KEY,
  tenant_id TEXT NOT NULL,
  plan_id TEXT NOT NULL,
  effective_from TEXT NOT NULL,
  effective_to TEXT,
  assigned_by_member_id TEXT,
  assigned_by_type TEXT NOT NULL DEFAULT 'member',
  assigned_by_label TEXT,
  reason TEXT NOT NULL DEFAULT '',
  created_at TEXT NOT NULL
);
CREATE UNIQUE INDEX IF NOT EXISTS idx_tpa_current
  ON tenant_plan_assignments(tenant_id) WHERE effective_to IS NULL;
CREATE INDEX IF NOT EXISTS idx_tpa_tenant_effective
  ON tenant_plan_assignments(tenant_id, effective_from DESC);
CREATE TABLE IF NOT EXISTS governance_period_usage (
  tenant_id TEXT NOT NULL,
  period_id TEXT NOT NULL,
  requests INTEGER NOT NULL DEFAULT 0,
  tokens INTEGER NOT NULL DEFAULT 0,
  cost_micros INTEGER NOT NULL DEFAULT 0,
  updated_at TEXT NOT NULL,
  PRIMARY KEY(tenant_id, period_id)
);
CREATE TABLE IF NOT EXISTS governance_leases (
  id TEXT PRIMARY KEY,
  request_id TEXT NOT NULL UNIQUE,
  tenant_id TEXT NOT NULL,
  key_id TEXT,
  model_requested TEXT NOT NULL,
  model_resolved TEXT,
  period_id TEXT NOT NULL,
  status TEXT NOT NULL,
  admitted_at TEXT NOT NULL,
  started_at TEXT,
  finished_at TEXT,
  settled_at TEXT,
  expires_at TEXT NOT NULL,
  input_tokens INTEGER NOT NULL DEFAULT 0,
  output_tokens INTEGER NOT NULL DEFAULT 0,
  tokens INTEGER NOT NULL DEFAULT 0,
  cost_micros INTEGER NOT NULL DEFAULT 0,
  error_category TEXT
);
CREATE INDEX IF NOT EXISTS idx_leases_tenant_admitted
  ON governance_leases(tenant_id, admitted_at);
CREATE INDEX IF NOT EXISTS idx_leases_tenant_model_admitted
  ON governance_leases(tenant_id, model_requested, admitted_at);
CREATE INDEX IF NOT EXISTS idx_leases_key_admitted
  ON governance_leases(key_id, admitted_at);
CREATE INDEX IF NOT EXISTS idx_leases_tenant_status_expires
  ON governance_leases(tenant_id, status, expires_at);
CREATE INDEX IF NOT EXISTS idx_leases_tenant_period_status
  ON governance_leases(tenant_id, period_id, status);
CREATE INDEX IF NOT EXISTS idx_leases_tenant_settled
  ON governance_leases(tenant_id, settled_at);
CREATE TABLE IF NOT EXISTS governance_denials (
  id TEXT PRIMARY KEY,
  request_id TEXT,
  tenant_id TEXT,
  key_id TEXT,
  model_requested TEXT,
  category TEXT NOT NULL,
  limit_type TEXT,
  http_status INTEGER NOT NULL,
  retry_after INTEGER,
  created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_denials_tenant_created
  ON governance_denials(tenant_id, created_at);
CREATE INDEX IF NOT EXISTS idx_denials_tenant_category_created
  ON governance_denials(tenant_id, category, created_at);
CREATE TABLE IF NOT EXISTS governance_alert_state (
  tenant_id TEXT NOT NULL,
  period_id TEXT NOT NULL,
  metric TEXT NOT NULL,
  threshold_percent INTEGER NOT NULL,
  triggered_at TEXT NOT NULL,
  PRIMARY KEY(tenant_id, period_id, metric, threshold_percent)
);
CREATE TABLE IF NOT EXISTS governance_config (
  key TEXT PRIMARY KEY,
  value TEXT NOT NULL,
  updated_at TEXT NOT NULL
);
"""


class GovernanceStore:
    def __init__(self, path: Path | str, *, clock: Callable[[], datetime.datetime] | None = None) -> None:
        self.path = Path(path)
        self.clock = clock or (lambda: datetime.datetime.now(datetime.UTC))
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self._connect() as connection:
            connection.executescript(_SCHEMA)
            for key, value in DEFAULT_CONFIG.items():
                connection.execute(
                    "INSERT OR IGNORE INTO governance_config (key, value, updated_at) VALUES (?, ?, ?)",
                    (key, json.dumps(value), self.now_iso()),
                )
            connection.commit()

    def _connect(self) -> sqlite3.Connection:
        return connect(self.path)

    @contextlib.contextmanager
    def tx(self) -> Iterator[sqlite3.Connection]:
        connection = self._connect()
        try:
            connection.execute("BEGIN IMMEDIATE")
            yield connection
            connection.commit()
        except Exception:
            connection.rollback()
            raise
        finally:
            connection.close()

    def now(self) -> datetime.datetime:
        current = self.clock()
        if current.tzinfo is None:
            return current.replace(tzinfo=datetime.UTC)
        return current.astimezone(datetime.UTC)

    def now_iso(self) -> str:
        return self.now().replace(microsecond=0).isoformat()

    def config(self) -> dict[str, Any]:
        result = dict(DEFAULT_CONFIG)
        with self._connect() as connection:
            rows = connection.execute("SELECT key, value FROM governance_config").fetchall()
        for row in rows:
            try:
                result[row["key"]] = json.loads(row["value"])
            except (TypeError, json.JSONDecodeError):
                result[row["key"]] = row["value"]
        return result

    def set_config(self, key: str, value: Any) -> None:
        if key not in DEFAULT_CONFIG:
            raise ValueError(f"unknown governance config: {key}")
        with self._connect() as connection:
            connection.execute(
                "INSERT INTO governance_config (key, value, updated_at) VALUES (?, ?, ?)"
                " ON CONFLICT(key) DO UPDATE SET value = excluded.value, updated_at = excluded.updated_at",
                (key, json.dumps(value, ensure_ascii=False), self.now_iso()),
            )
            connection.commit()

    # ---- plans / assignments reads -------------------------------------
    @staticmethod
    def plan_row(row: sqlite3.Row | dict[str, Any]) -> dict[str, Any]:
        value = dict(row)
        value["is_default"] = bool(value["is_default"])
        for field in ("allowed_models", "model_rate_limits"):
            try:
                value[field] = json.loads(value.get(field) or "[]")
            except (TypeError, json.JSONDecodeError):
                value[field] = []
        return value

    def current_plan(self, tenant_id: str) -> tuple[dict[str, Any] | None, dict[str, Any] | None]:
        with self._connect() as connection:
            assignment_row = connection.execute(
                "SELECT * FROM tenant_plan_assignments"
                " WHERE tenant_id = ? AND effective_to IS NULL LIMIT 1",
                (tenant_id,),
            ).fetchone()
            if assignment_row is None:
                return None, None
            assignment = dict(assignment_row)
            plan = connection.execute(
                "SELECT * FROM plans WHERE id = ?", (assignment["plan_id"],)
            ).fetchone()
        if plan is None:
            return None, None
        return self.plan_row(plan), assignment
