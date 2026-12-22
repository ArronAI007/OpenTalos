"""Governance schema, migrations and config defaults (019 T003)."""

from __future__ import annotations

from governance_platform.store import GovernanceStore


def test_schema_tables_columns_and_config_defaults(tmp_path) -> None:
    db = tmp_path / "gov.db"
    store = GovernanceStore(db)
    with store._connect() as connection:
        tables = {r["name"] for r in connection.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        assert {
            "plans", "tenant_plan_assignments", "governance_period_usage",
            "governance_leases", "governance_denials", "governance_alert_state",
            "governance_config",
        } <= tables
        def cols(table: str) -> set[str]:
            return {r["name"] for r in connection.execute(f"PRAGMA table_info({table})")}
        assert {"id", "code", "name", "description", "status", "is_default", "allowed_models",
                "monthly_requests", "monthly_tokens", "monthly_cost_micros", "rpm", "tpm",
                "max_concurrency", "model_rate_limits", "overage_mode", "created_at",
                "updated_at", "created_by_member_id", "updated_by_member_id", "archived_at"} <= cols("plans")
        assert {"id", "tenant_id", "plan_id", "effective_from", "effective_to",
                "assigned_by_member_id", "assigned_by_type", "assigned_by_label", "reason",
                "created_at"} <= cols("tenant_plan_assignments")
        assert {"tenant_id", "period_id", "requests", "tokens", "cost_micros", "updated_at"} <= cols("governance_period_usage")
        assert {"id", "request_id", "tenant_id", "key_id", "model_requested", "model_resolved",
                "period_id", "status", "admitted_at", "started_at", "finished_at", "settled_at",
                "expires_at", "input_tokens", "output_tokens", "tokens", "cost_micros",
                "error_category"} <= cols("governance_leases")
        assert {"id", "request_id", "tenant_id", "key_id", "model_requested", "category",
                "limit_type", "http_status", "retry_after", "created_at"} <= cols("governance_denials")
        assert {"tenant_id", "period_id", "metric", "threshold_percent", "triggered_at"} <= cols("governance_alert_state")
        assert {"key", "value", "updated_at"} <= cols("governance_config")
    config = store.config()
    assert config["quota_alert_thresholds"] == [80, 100]
    assert config["stale_lease_seconds"] == 900
    # idempotent re-open keeps data/config
    store.set_config("quota_alert_thresholds", [70, 90, 100])
    reopened = GovernanceStore(db)
    assert reopened.config()["quota_alert_thresholds"] == [70, 90, 100]
    assert reopened.config()["stale_lease_seconds"] == 900
