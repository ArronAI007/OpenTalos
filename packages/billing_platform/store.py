"""SQLite storage and migrations for the billing platform (017)."""

from __future__ import annotations

import contextlib
import datetime
import json
import sqlite3
import uuid
from pathlib import Path
from typing import Any, Iterator

from storage.sqlite import connect

DEFAULT_TENANT_NAME = "Default"
DEFAULT_CONFIG: dict[str, Any] = {
    "default_markup_basis_points": 0,
    "session_ttl_seconds": 43200,
    "order_ttl_seconds": 86400,
    "estimate_safety_basis_points": 12000,
    "free_grant_rules": [],
    "billing_timezone": "",
}

_SCHEMA = """
CREATE TABLE IF NOT EXISTS tenants (
  id TEXT PRIMARY KEY,
  name TEXT NOT NULL UNIQUE,
  status TEXT NOT NULL DEFAULT 'active',
  currency TEXT NOT NULL DEFAULT 'USD',
  timezone TEXT NOT NULL DEFAULT '',
  is_default INTEGER NOT NULL DEFAULT 0,
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS tenant_members (
  id TEXT PRIMARY KEY,
  tenant_id TEXT NOT NULL,
  username TEXT NOT NULL UNIQUE,
  display_name TEXT NOT NULL DEFAULT '',
  password_hash TEXT NOT NULL,
  role TEXT NOT NULL,
  status TEXT NOT NULL DEFAULT 'active',
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL,
  last_login_at TEXT
);
CREATE TABLE IF NOT EXISTS member_sessions (
  id TEXT PRIMARY KEY,
  member_id TEXT NOT NULL,
  token_hash TEXT NOT NULL UNIQUE,
  created_at TEXT NOT NULL,
  expires_at TEXT NOT NULL,
  revoked_at TEXT,
  last_seen_at TEXT,
  identity_id TEXT,
  oidc_access_token TEXT,
  last_recheck_at TEXT
);
CREATE TABLE IF NOT EXISTS tenant_audit_log (
  id TEXT PRIMARY KEY,
  tenant_id TEXT,
  actor_member_id TEXT,
  action TEXT NOT NULL,
  details TEXT NOT NULL DEFAULT '{}',
  created_at TEXT NOT NULL,
  actor_type TEXT NOT NULL DEFAULT 'member',
  actor_label TEXT,
  target_type TEXT,
  target_id TEXT,
  result TEXT NOT NULL DEFAULT 'ok',
  reason TEXT,
  client_ip TEXT
);
CREATE TABLE IF NOT EXISTS wallets (
  tenant_id TEXT PRIMARY KEY,
  currency TEXT NOT NULL,
  balance_micros INTEGER NOT NULL DEFAULT 0,
  frozen_micros INTEGER NOT NULL DEFAULT 0,
  debt_micros INTEGER NOT NULL DEFAULT 0,
  lifetime_spent_micros INTEGER NOT NULL DEFAULT 0,
  updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS wallet_ledger (
  id TEXT PRIMARY KEY,
  tenant_id TEXT NOT NULL,
  entry_type TEXT NOT NULL,
  amount_micros INTEGER NOT NULL,
  currency TEXT NOT NULL,
  ref_type TEXT,
  ref_id TEXT,
  idempotency_key TEXT NOT NULL UNIQUE,
  operator_member_id TEXT,
  note TEXT,
  created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_wallet_ledger_tenant_created
  ON wallet_ledger(tenant_id, created_at);
CREATE TABLE IF NOT EXISTS billing_charges (
  id TEXT PRIMARY KEY,
  request_id TEXT NOT NULL UNIQUE,
  tenant_id TEXT NOT NULL,
  key_id TEXT,
  model_requested TEXT,
  model_resolved TEXT,
  period_start TEXT NOT NULL,
  price_snapshot TEXT NOT NULL,
  estimated_micros INTEGER NOT NULL DEFAULT 0,
  reserved_micros INTEGER NOT NULL DEFAULT 0,
  status TEXT NOT NULL DEFAULT 'reserved',
  charge_micros INTEGER,
  cost_micros INTEGER,
  margin_micros INTEGER,
  free_used_micros INTEGER NOT NULL DEFAULT 0,
  free_used_tokens INTEGER NOT NULL DEFAULT 0,
  input_tokens INTEGER NOT NULL DEFAULT 0,
  output_tokens INTEGER NOT NULL DEFAULT 0,
  cached_tokens INTEGER NOT NULL DEFAULT 0,
  reasoning_tokens INTEGER NOT NULL DEFAULT 0,
  late_settle INTEGER NOT NULL DEFAULT 0,
  created_at TEXT NOT NULL,
  settled_at TEXT,
  released_at TEXT
);
CREATE INDEX IF NOT EXISTS idx_billing_charges_tenant_period
  ON billing_charges(tenant_id, period_start, status);
CREATE TABLE IF NOT EXISTS model_sale_prices (
  id TEXT PRIMARY KEY,
  model_id TEXT NOT NULL,
  input_per_mtok_micros INTEGER NOT NULL DEFAULT 0,
  output_per_mtok_micros INTEGER NOT NULL DEFAULT 0,
  cached_per_mtok_micros INTEGER NOT NULL DEFAULT 0,
  reasoning_per_mtok_micros INTEGER NOT NULL DEFAULT 0,
  markup_basis_points INTEGER,
  explicit_free INTEGER NOT NULL DEFAULT 0,
  effective_from TEXT NOT NULL,
  created_by_member_id TEXT,
  updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_sale_prices_model_effective
  ON model_sale_prices(model_id, effective_from);
CREATE TABLE IF NOT EXISTS free_allowance_grants (
  id TEXT PRIMARY KEY,
  tenant_id TEXT NOT NULL,
  kind TEXT NOT NULL,
  scope_model TEXT,
  total_micros INTEGER NOT NULL DEFAULT 0,
  total_tokens INTEGER NOT NULL DEFAULT 0,
  used_micros INTEGER NOT NULL DEFAULT 0,
  used_tokens INTEGER NOT NULL DEFAULT 0,
  source TEXT NOT NULL DEFAULT 'manual',
  rule_id TEXT,
  period_type TEXT NOT NULL DEFAULT 'once',
  period_start TEXT,
  expires_at TEXT,
  status TEXT NOT NULL DEFAULT 'active',
  created_by_member_id TEXT,
  note TEXT,
  created_at TEXT NOT NULL
);
CREATE UNIQUE INDEX IF NOT EXISTS idx_free_grant_auto_unique
  ON free_allowance_grants(tenant_id, rule_id, period_start, kind, COALESCE(scope_model, ''), source)
  WHERE source = 'auto';
CREATE TABLE IF NOT EXISTS billing_periods (
  id TEXT PRIMARY KEY,
  period_start TEXT NOT NULL,
  period_end TEXT NOT NULL,
  status TEXT NOT NULL DEFAULT 'open',
  currency TEXT NOT NULL DEFAULT 'USD',
  closed_at TEXT,
  closed_by TEXT
);
CREATE TABLE IF NOT EXISTS billing_statements (
  id TEXT PRIMARY KEY,
  tenant_id TEXT NOT NULL,
  period_id TEXT NOT NULL,
  currency TEXT NOT NULL,
  status TEXT NOT NULL DEFAULT 'closed',
  charge_total_micros INTEGER NOT NULL DEFAULT 0,
  refund_total_micros INTEGER NOT NULL DEFAULT 0,
  adjust_total_micros INTEGER NOT NULL DEFAULT 0,
  billable_micros INTEGER NOT NULL DEFAULT 0,
  details_json TEXT NOT NULL DEFAULT '{}',
  differences_json TEXT NOT NULL DEFAULT '[]',
  window_start TEXT NOT NULL,
  window_end TEXT NOT NULL,
  generated_at TEXT NOT NULL,
  UNIQUE(tenant_id, period_id)
);
CREATE TABLE IF NOT EXISTS invoice_requests (
  id TEXT PRIMARY KEY,
  tenant_id TEXT NOT NULL,
  statement_id TEXT NOT NULL,
  amount_micros INTEGER NOT NULL,
  status TEXT NOT NULL DEFAULT 'requested',
  requested_by_member_id TEXT,
  note TEXT,
  issued_at TEXT,
  issued_by_member_id TEXT,
  void_reason TEXT,
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS payment_orders (
  id TEXT PRIMARY KEY,
  tenant_id TEXT NOT NULL,
  amount_micros INTEGER NOT NULL,
  currency TEXT NOT NULL,
  method TEXT NOT NULL,
  provider_order_id TEXT,
  status TEXT NOT NULL DEFAULT 'pending',
  created_by_member_id TEXT,
  external_txn_id TEXT,
  note TEXT,
  created_at TEXT NOT NULL,
  paid_at TEXT,
  expires_at TEXT,
  updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS payment_events (
  id TEXT PRIMARY KEY,
  order_id TEXT,
  provider TEXT NOT NULL,
  provider_event_id TEXT UNIQUE,
  event_type TEXT,
  amount_micros INTEGER,
  status TEXT NOT NULL,
  signature_valid INTEGER NOT NULL DEFAULT 0,
  payload_summary TEXT,
  created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS refunds (
  id TEXT PRIMARY KEY,
  tenant_id TEXT NOT NULL,
  order_id TEXT NOT NULL,
  amount_micros INTEGER NOT NULL,
  reason TEXT,
  status TEXT NOT NULL DEFAULT 'completed',
  operator_member_id TEXT,
  created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS billing_reconciliations (
  id TEXT PRIMARY KEY,
  tenant_id TEXT,
  period_start TEXT NOT NULL,
  period_end TEXT NOT NULL,
  channel_summary_json TEXT NOT NULL DEFAULT '{}',
  platform_summary_json TEXT NOT NULL DEFAULT '{}',
  differences_json TEXT NOT NULL DEFAULT '[]',
  generated_by TEXT,
  created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS tenant_budget_rules (
  tenant_id TEXT PRIMARY KEY,
  monthly_soft_micros INTEGER,
  hard_limit_micros INTEGER,
  low_balance_micros INTEGER,
  channels TEXT NOT NULL DEFAULT '["inbox"]',
  webhook_url TEXT,
  enabled INTEGER NOT NULL DEFAULT 1,
  last_period_start TEXT,
  triggered TEXT NOT NULL DEFAULT '{}',
  updated_at TEXT NOT NULL,
  updated_by_member_id TEXT
);
CREATE TABLE IF NOT EXISTS alert_events (
  id TEXT PRIMARY KEY,
  tenant_id TEXT NOT NULL,
  rule_kind TEXT NOT NULL,
  threshold_micros INTEGER,
  current_micros INTEGER,
  channel TEXT NOT NULL,
  status TEXT NOT NULL,
  error TEXT,
  created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS billing_config (
  key TEXT PRIMARY KEY,
  value TEXT NOT NULL,
  updated_at TEXT NOT NULL
);
"""


def now() -> str:
    return datetime.datetime.now(datetime.timezone.utc).replace(microsecond=0).isoformat()


class BillingStore:
    def __init__(self, path: Path | str, *, default_currency: str = "USD") -> None:
        self.path = Path(path)
        self.default_currency = (default_currency or "USD").upper()
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self._connect() as connection:
            connection.executescript(_SCHEMA)
            charge_columns = {
                row["name"] for row in connection.execute("PRAGMA table_info(billing_charges)")
            }
            if "late_settle" not in charge_columns:
                connection.execute(
                    "ALTER TABLE billing_charges ADD COLUMN late_settle INTEGER NOT NULL DEFAULT 0"
                )
            session_columns = {
                row["name"] for row in connection.execute("PRAGMA table_info(member_sessions)")
            }
            for column, statement in (
                ("identity_id", "ALTER TABLE member_sessions ADD COLUMN identity_id TEXT"),
                ("oidc_access_token", "ALTER TABLE member_sessions ADD COLUMN oidc_access_token TEXT"),
                ("last_recheck_at", "ALTER TABLE member_sessions ADD COLUMN last_recheck_at TEXT"),
            ):
                if column not in session_columns:
                    connection.execute(statement)
            audit_columns = {
                row["name"] for row in connection.execute("PRAGMA table_info(tenant_audit_log)")
            }
            for column, statement in (
                ("actor_type", "ALTER TABLE tenant_audit_log ADD COLUMN actor_type TEXT NOT NULL DEFAULT 'member'"),
                ("actor_label", "ALTER TABLE tenant_audit_log ADD COLUMN actor_label TEXT"),
                ("target_type", "ALTER TABLE tenant_audit_log ADD COLUMN target_type TEXT"),
                ("target_id", "ALTER TABLE tenant_audit_log ADD COLUMN target_id TEXT"),
                ("result", "ALTER TABLE tenant_audit_log ADD COLUMN result TEXT NOT NULL DEFAULT 'ok'"),
                ("reason", "ALTER TABLE tenant_audit_log ADD COLUMN reason TEXT"),
                ("client_ip", "ALTER TABLE tenant_audit_log ADD COLUMN client_ip TEXT"),
            ):
                if column not in audit_columns:
                    connection.execute(statement)
            for key, value in DEFAULT_CONFIG.items():
                connection.execute(
                    "INSERT OR IGNORE INTO billing_config (key, value, updated_at) VALUES (?, ?, ?)",
                    (key, json.dumps(value), now()),
                )
            tables = {
                row["name"]
                for row in connection.execute(
                    "SELECT name FROM sqlite_master WHERE type='table'"
                )
            }
            if "gateway_keys" in tables:
                columns = {
                    row["name"] for row in connection.execute("PRAGMA table_info(gateway_keys)")
                }
                for column, statement in (
                    ("tenant_id", "ALTER TABLE gateway_keys ADD COLUMN tenant_id TEXT"),
                    ("created_by_member_id", "ALTER TABLE gateway_keys ADD COLUMN created_by_member_id TEXT"),
                ):
                    if column not in columns:
                        connection.execute(statement)
        self.ensure_default_tenant()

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

    # ---- config --------------------------------------------------------
    def config(self) -> dict[str, Any]:
        with self._connect() as connection:
            rows = connection.execute("SELECT key, value FROM billing_config").fetchall()
        result = dict(DEFAULT_CONFIG)
        for row in rows:
            try:
                result[row["key"]] = json.loads(row["value"])
            except (TypeError, json.JSONDecodeError):
                result[row["key"]] = row["value"]
        return result

    def set_config(self, key: str, value: Any) -> None:
        if key not in DEFAULT_CONFIG:
            raise ValueError(f"unknown billing config: {key}")
        with self._connect() as connection:
            connection.execute(
                "INSERT INTO billing_config (key, value, updated_at) VALUES (?, ?, ?)"
                " ON CONFLICT(key) DO UPDATE SET value = excluded.value, updated_at = excluded.updated_at",
                (key, json.dumps(value, ensure_ascii=False), now()),
            )

    # ---- tenants -------------------------------------------------------
    def default_tenant(self) -> dict[str, Any]:
        with self._connect() as connection:
            row = connection.execute(
                "SELECT * FROM tenants WHERE is_default = 1 LIMIT 1"
            ).fetchone()
        if row is None:
            return self.ensure_default_tenant()
        return dict(row)

    def ensure_default_tenant(self, currency: str | None = None) -> dict[str, Any]:
        currency = (currency or self.default_currency).upper()
        with self._connect() as connection:
            row = connection.execute(
                "SELECT * FROM tenants WHERE is_default = 1 LIMIT 1"
            ).fetchone()
            if row is None:
                tenant_id = uuid.uuid4().hex
                stamp = now()
                connection.execute(
                    "INSERT INTO tenants (id, name, status, currency, timezone, is_default, created_at, updated_at)"
                    " VALUES (?, ?, 'active', ?, '', 1, ?, ?)",
                    (tenant_id, DEFAULT_TENANT_NAME, currency, stamp, stamp),
                )
                connection.execute(
                    "INSERT OR IGNORE INTO wallets (tenant_id, currency, updated_at) VALUES (?, ?, ?)",
                    (tenant_id, currency, stamp),
                )
                row = connection.execute("SELECT * FROM tenants WHERE id = ?", (tenant_id,)).fetchone()
            tenant = dict(row)
            connection.execute(
                "INSERT OR IGNORE INTO wallets (tenant_id, currency, updated_at) VALUES (?, ?, ?)",
                (tenant["id"], tenant["currency"], now()),
            )
            # backfill legacy gateway keys to the default tenant
            tables = {
                r["name"]
                for r in connection.execute("SELECT name FROM sqlite_master WHERE type='table'")
            }
            if "gateway_keys" in tables:
                columns = {
                    r["name"] for r in connection.execute("PRAGMA table_info(gateway_keys)")
                }
                if "tenant_id" in columns:
                    connection.execute(
                        "UPDATE gateway_keys SET tenant_id = ? WHERE tenant_id IS NULL",
                        (tenant["id"],),
                    )
        return tenant

    def audit(
        self,
        tenant_id: str | None,
        actor_member_id: str | None,
        action: str,
        details: dict[str, Any] | None = None,
        *,
        actor_type: str = "member",
        actor_label: str | None = None,
        target_type: str | None = None,
        target_id: str | None = None,
        result: str = "ok",
        reason: str | None = None,
        client_ip: str | None = None,
    ) -> None:
        with self._connect() as connection:
            connection.execute(
                "INSERT INTO tenant_audit_log"
                " (id, tenant_id, actor_member_id, action, details, created_at,"
                " actor_type, actor_label, target_type, target_id, result, reason, client_ip)"
                " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    uuid.uuid4().hex,
                    tenant_id,
                    actor_member_id,
                    action,
                    json.dumps(details or {}, ensure_ascii=False),
                    now(),
                    actor_type,
                    (actor_label or "")[:200] or None,
                    target_type,
                    target_id,
                    result,
                    (reason or "")[:300] or None,
                    client_ip,
                ),
            )
