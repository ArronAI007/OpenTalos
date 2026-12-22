"""Billing schema, default tenant and legacy key backfill (017 T004/T005)."""

from __future__ import annotations

from pathlib import Path

from billing_platform.auth import AuthService
from billing_platform.store import BillingStore, DEFAULT_CONFIG
from gateway_access.store import GatewayAccessStore


def test_schema_tables_config_and_default_tenant(tmp_path: Path) -> None:
    path = tmp_path / "chat.db"
    store = BillingStore(path)
    with store._connect() as connection:
        tables = {row["name"] for row in connection.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        indexes = {row["name"] for row in connection.execute("SELECT name FROM sqlite_master WHERE type='index'")}
    for table in (
        "tenants", "tenant_members", "member_sessions", "tenant_audit_log", "wallets",
        "wallet_ledger", "billing_charges", "model_sale_prices", "free_allowance_grants",
        "billing_periods", "billing_statements", "invoice_requests", "payment_orders",
        "payment_events", "refunds", "billing_reconciliations", "tenant_budget_rules",
        "alert_events", "billing_config",
    ):
        assert table in tables
    assert "idx_free_grant_auto_unique" in indexes
    tenant = store.default_tenant()
    assert tenant["is_default"] == 1 and tenant["status"] == "active"
    wallet = store._connect().execute("SELECT * FROM wallets WHERE tenant_id = ?", (tenant["id"],)).fetchone()
    assert wallet["balance_micros"] == 0 and wallet["currency"] == "USD"
    config = store.config()
    for key, value in DEFAULT_CONFIG.items():
        assert key in config
        if key not in {"billing_timezone", "free_grant_rules"}:
            assert config[key] == value
    assert config["billing_timezone"] == ""
    assert config["free_grant_rules"] == []
    # idempotent re-open
    again = BillingStore(path)
    assert len(AuthService(again).list_tenants()) == 1


def test_legacy_gateway_keys_backfilled_to_default_tenant(tmp_path: Path) -> None:
    path = tmp_path / "chat.db"
    access = GatewayAccessStore(path)
    key = access.create_key(name="legacy", scopes=["chat.read"])
    store = BillingStore(path)
    tenant = store.default_tenant()
    keys = access.list_keys()
    assert keys[0]["id"] == key["id"]
    assert keys[0]["tenant_id"] == tenant["id"]
