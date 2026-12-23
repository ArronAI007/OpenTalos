"""Guardrail schema/config defaults (020 T003)."""

from __future__ import annotations

from guardrail_platform.store import GuardrailStore


def test_guardrail_schema_and_defaults(tmp_path) -> None:
    db = tmp_path / "g.db"
    store = GuardrailStore(db)
    with store._connect() as connection:
        tables = {r["name"] for r in connection.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        assert {"guardrail_policies", "guardrail_rules", "guardrail_provider_configs",
                "guardrail_events", "guardrail_config"} <= tables
        def cols(table): return {r["name"] for r in connection.execute(f"PRAGMA table_info({table})")}
        assert {"id", "tenant_id", "is_template", "name", "description", "enabled", "priority",
                "stage", "scope_models", "allowlist", "stream_buffer_chars", "fail_mode",
                "use_external_provider", "created_at", "updated_at", "created_by_member_id",
                "updated_by_member_id"} <= cols("guardrail_policies")
        assert {"id", "policy_id", "tenant_id", "name", "category", "match_type", "action",
                "stage", "patterns", "threshold", "priority", "enabled", "display_label",
                "created_at", "updated_at", "created_by_member_id", "updated_by_member_id"} <= cols("guardrail_rules")
        assert {"tenant_id", "enabled", "provider_name", "provider_type", "endpoint", "plugin_id",
                "credential_encrypted", "timeout_seconds", "confidence_threshold", "send_raw_content",
                "outbound_ack", "raw_ack_by_member_id", "raw_ack_at", "health_status", "last_error",
                "last_checked_at", "created_at", "updated_at", "updated_by_member_id"} <= cols("guardrail_provider_configs")
        assert {"id", "request_id", "tenant_id", "key_id", "model", "policy_id", "rule_id",
                "category", "action", "stage", "source", "result", "provider_name",
                "provider_latency_ms", "match_count", "error_code", "http_status", "created_at"} <= cols("guardrail_events")
        assert {"key", "value", "updated_at"} <= cols("guardrail_config")
        idx = [r["name"] for r in connection.execute("PRAGMA index_list(guardrail_policies)")]
        assert any("template" in name for name in idx)
    config = store.config()
    assert config["stream_buffer_default_chars"] == 512
    assert config["stream_buffer_max_chars"] == 4096
    assert config["external_provider_allowed"] is True
    assert config["auto_apply_platform_template"] is False
    store.set_config("event_retention_days", 30)
    assert GuardrailStore(db).config()["event_retention_days"] == 30
