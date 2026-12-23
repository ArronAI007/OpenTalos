"""SQLite storage for guardrail policies, rules, providers, events and config (020)."""

from __future__ import annotations

import contextlib
import datetime
import json
import sqlite3
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

from storage.sqlite import connect

from guardrail_platform.bounds import DEFAULT_CONFIG

_SCHEMA = """
CREATE TABLE IF NOT EXISTS guardrail_policies (
  id TEXT PRIMARY KEY,
  tenant_id TEXT,
  is_template INTEGER NOT NULL DEFAULT 0,
  name TEXT NOT NULL,
  description TEXT NOT NULL DEFAULT '',
  enabled INTEGER NOT NULL DEFAULT 0,
  priority INTEGER NOT NULL DEFAULT 100,
  stage TEXT NOT NULL DEFAULT 'both',
  scope_models TEXT NOT NULL DEFAULT '[]',
  allowlist TEXT NOT NULL DEFAULT '[]',
  stream_buffer_chars INTEGER NOT NULL DEFAULT 512,
  fail_mode TEXT NOT NULL DEFAULT 'fail_closed',
  use_external_provider INTEGER NOT NULL DEFAULT 1,
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL,
  created_by_member_id TEXT,
  updated_by_member_id TEXT
);
CREATE UNIQUE INDEX IF NOT EXISTS idx_guardrail_template_unique
  ON guardrail_policies(is_template) WHERE is_template = 1;
CREATE INDEX IF NOT EXISTS idx_guardrail_policies_tenant
  ON guardrail_policies(tenant_id, priority, created_at);
CREATE TABLE IF NOT EXISTS guardrail_rules (
  id TEXT PRIMARY KEY,
  policy_id TEXT NOT NULL,
  tenant_id TEXT,
  name TEXT NOT NULL,
  category TEXT NOT NULL,
  match_type TEXT NOT NULL,
  action TEXT NOT NULL,
  stage TEXT NOT NULL DEFAULT 'both',
  patterns TEXT NOT NULL DEFAULT '[]',
  threshold REAL,
  priority INTEGER NOT NULL DEFAULT 100,
  enabled INTEGER NOT NULL DEFAULT 1,
  display_label TEXT,
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL,
  created_by_member_id TEXT,
  updated_by_member_id TEXT,
  FOREIGN KEY(policy_id) REFERENCES guardrail_policies(id) ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS idx_guardrail_rules_policy
  ON guardrail_rules(policy_id, priority, created_at);
CREATE TABLE IF NOT EXISTS guardrail_provider_configs (
  tenant_id TEXT PRIMARY KEY,
  enabled INTEGER NOT NULL DEFAULT 0,
  provider_name TEXT NOT NULL,
  provider_type TEXT NOT NULL DEFAULT 'http',
  endpoint TEXT,
  plugin_id TEXT,
  credential_encrypted TEXT,
  timeout_seconds INTEGER NOT NULL DEFAULT 5,
  confidence_threshold REAL NOT NULL DEFAULT 0.5,
  send_raw_content INTEGER NOT NULL DEFAULT 0,
  outbound_ack INTEGER NOT NULL DEFAULT 0,
  raw_ack_by_member_id TEXT,
  raw_ack_at TEXT,
  health_status TEXT NOT NULL DEFAULT 'unknown',
  last_error TEXT,
  last_checked_at TEXT,
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL,
  updated_by_member_id TEXT
);
CREATE TABLE IF NOT EXISTS guardrail_events (
  id TEXT PRIMARY KEY,
  request_id TEXT,
  tenant_id TEXT,
  key_id TEXT,
  model TEXT,
  policy_id TEXT,
  rule_id TEXT,
  category TEXT,
  action TEXT NOT NULL,
  stage TEXT NOT NULL,
  source TEXT NOT NULL DEFAULT 'local',
  result TEXT NOT NULL,
  provider_name TEXT,
  provider_latency_ms INTEGER,
  match_count INTEGER NOT NULL DEFAULT 0,
  error_code TEXT,
  http_status INTEGER,
  created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_guardrail_events_tenant_created
  ON guardrail_events(tenant_id, created_at);
CREATE INDEX IF NOT EXISTS idx_guardrail_events_tenant_filter
  ON guardrail_events(tenant_id, category, action, stage);
CREATE INDEX IF NOT EXISTS idx_guardrail_events_request
  ON guardrail_events(request_id);
CREATE INDEX IF NOT EXISTS idx_guardrail_events_created
  ON guardrail_events(created_at);
CREATE TABLE IF NOT EXISTS guardrail_config (
  key TEXT PRIMARY KEY,
  value TEXT NOT NULL,
  updated_at TEXT NOT NULL
);
"""


class GuardrailStore:
    def __init__(self, path: Path | str, *, clock: Callable[[], datetime.datetime] | None = None) -> None:
        self.path = Path(path)
        self.clock = clock or (lambda: datetime.datetime.now(datetime.UTC))
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self._connect() as connection:
            connection.executescript(_SCHEMA)
            for key, value in DEFAULT_CONFIG.items():
                connection.execute(
                    "INSERT OR IGNORE INTO guardrail_config (key, value, updated_at) VALUES (?, ?, ?)",
                    (key, json.dumps(value, ensure_ascii=False), self.now_iso()),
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
            current = current.replace(tzinfo=datetime.UTC)
        return current.astimezone(datetime.UTC)

    def now_iso(self) -> str:
        return self.now().replace(microsecond=0).isoformat()

    def config(self) -> dict[str, Any]:
        result = dict(DEFAULT_CONFIG)
        with self._connect() as connection:
            rows = connection.execute("SELECT key, value FROM guardrail_config").fetchall()
        for row in rows:
            try:
                result[row["key"]] = json.loads(row["value"])
            except (TypeError, json.JSONDecodeError):
                result[row["key"]] = row["value"]
        return result

    def set_config(self, key: str, value: Any) -> None:
        if key not in DEFAULT_CONFIG:
            raise ValueError(f"unknown guardrail config: {key}")
        with self._connect() as connection:
            connection.execute(
                "INSERT INTO guardrail_config (key, value, updated_at) VALUES (?, ?, ?)"
                " ON CONFLICT(key) DO UPDATE SET value = excluded.value, updated_at = excluded.updated_at",
                (key, json.dumps(value, ensure_ascii=False), self.now_iso()),
            )
            connection.commit()
