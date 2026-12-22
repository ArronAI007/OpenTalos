"""Identity schema/migrations/config defaults (018 T004/T005)."""

from __future__ import annotations

from billing_platform.service import BillingService
from gateway_access.store import GatewayAccessStore
from identity_platform.service import IdentityService
from identity_platform.store import DEFAULT_CONFIG, IdentityStore


def test_identity_tables_columns_and_config_defaults(tmp_path) -> None:
    path = tmp_path / "chat.db"
    billing = BillingService(path)
    access = GatewayAccessStore(path)
    identity = IdentityService(path, billing=billing, access_store=access)
    with identity.store._connect() as connection:
        tables = {
            row["name"] for row in connection.execute("SELECT name FROM sqlite_master WHERE type='table'")
        }
        gateway_cols = {row["name"] for row in connection.execute("PRAGMA table_info(gateway_keys)")}
        audit_cols = {row["name"] for row in connection.execute("PRAGMA table_info(tenant_audit_log)")}
        session_cols = {row["name"] for row in connection.execute("PRAGMA table_info(member_sessions)")}
    for table in (
        "identity_config", "tenant_login_policies", "oidc_providers", "oidc_login_transactions",
        "external_identities", "issuer_keys", "oidc_provider_health", "jti_replays",
        "token_exchange_records", "key_expiry_notices",
    ):
        assert table in tables
    for column in (
        "expires_at", "source", "issuer_key_id", "external_issuer", "external_subject",
        "external_jti", "rotated_from_key_id", "expired_at",
    ):
        assert column in gateway_cols
    for column in (
        "actor_type", "actor_label", "target_type", "target_id", "result", "reason", "client_ip",
    ):
        assert column in audit_cols
    for column in ("identity_id", "oidc_access_token", "last_recheck_at"):
        assert column in session_cols
    config = identity.get_config()
    assert config["short_key_default_ttl_seconds"] == 900
    assert config["short_key_max_ttl_seconds"] == 86400
    assert config["oidc_session_recheck_seconds"] == 300
    assert config["token_exchange_require_jti"] is True
    assert config["local_admin_fallback_enabled"] is True
    # idempotent reopen keeps defaults
    again = IdentityStore(path)
    assert again.config()["token_exchange_require_jti"] is True
    assert set(DEFAULT_CONFIG) <= set(again.config())
