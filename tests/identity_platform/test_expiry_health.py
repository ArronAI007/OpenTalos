"""Expiry notice dedupe, cleanup scheduling and /healthz identity summary (018 T045)."""

from __future__ import annotations

import datetime

import httpx
from gateway.service import GatewayService
from identity_platform.service import health_for_db
from model_platform.control_plane import ControlPlaneStore

from apps.gateway.main import create_app


class NoopUpstream:
    async def complete(self, resolved, payload):
        raise AssertionError("not used")

    async def stream(self, resolved, payload):
        raise AssertionError("not used")


def test_healthz_includes_identity_summary_without_secrets(tmp_path, monkeypatch) -> None:
    db = tmp_path / "gateway.db"
    monkeypatch.setenv("OPENTALOS_DB_PATH", str(db))
    store = ControlPlaneStore(db)
    from billing_platform.service import BillingService
    from identity_platform.service import IdentityService

    billing = BillingService(db, control_store=store)
    identity = IdentityService(db, billing=billing)
    tenant = billing.store.default_tenant()
    identity.oidc.update_config(tenant["id"], {
        "name": "Health IdP", "issuer": "https://idp.health.test", "client_id": "health-client",
        "client_secret": "HEALTH-SECRET", "redirect_uri": "http://127.0.0.1:8400/api/identity/oidc/callback",
        "enabled": True,
    })
    issuer = identity.issuers.create_issuer(tenant["id"], {
        "name": "health-issuer", "max_ttl_seconds": 3600, "allowed_models": ["m"], "allowed_scopes": ["chat.read"],
    })
    key = identity.issuers.create_short_key(tenant["id"], {"name": "health-key", "ttl_seconds": 600}, issuer_id=issuer["id"])
    summary = health_for_db(db)
    assert summary["oidc_providers_enabled"] == 1
    assert summary["issuer_keys_active"] == 1
    assert summary["short_keys_active"] >= 1
    assert "HEALTH-SECRET" not in str(summary)
    assert key["key"] not in str(summary) and issuer["key"] not in str(summary)
    # /healthz exposes identity summary on gateway app
    import asyncio

    async def check():
        app = create_app(GatewayService(store, upstreams={"openai-compatible": NoopUpstream()}))
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
            return (await client.get("/healthz")).json()

    payload = asyncio.run(check())
    assert payload["identity"]["oidc_providers_enabled"] == 1
    assert payload["identity"]["issuer_keys_active"] == 1
    assert payload["identity"]["short_keys_active"] >= 1
    assert "HEALTH-SECRET" not in str(payload)
    assert key["key"] not in str(payload)


def test_schedule_expires_keys_and_prunes_replays(identity_env) -> None:
    identity, billing, access, _mock, _db = identity_env
    tenant = billing.store.default_tenant()
    issuer = identity.issuers.create_issuer(tenant["id"], {
        "name": "schedule-issuer", "max_ttl_seconds": 3600,
        "allowed_models": ["m"], "allowed_scopes": ["chat.read"],
    })
    key = identity.issuers.create_short_key(tenant["id"], {
        "name": "schedule-key", "ttl_seconds": 600,
    }, issuer_id=issuer["id"])
    now = datetime.datetime.now(datetime.UTC).replace(microsecond=0)
    past = (now - datetime.timedelta(seconds=30)).isoformat()
    with access._connect() as connection:
        connection.execute("UPDATE gateway_keys SET expires_at = ? WHERE id = ?", (past, key["id"]))
    notes: list[str] = []
    identity.notifier = lambda title, body: notes.append(title)
    result = identity.check_schedule(now=now)
    assert result["expired"] == 1
    second = identity.check_schedule(now=now)
    assert second["expired"] == 0
    assert access.get_key(key["id"])["expired_at"] == now.isoformat()
    assert any(e["action"] == "key.expired" for e in identity.store.query_audit(tenant["id"]))
    # jti replay rows expired are pruned
    with identity.store.tx() as connection:
        connection.execute(
            "INSERT INTO jti_replays (issuer, jti, subject, expires_at, used_at) VALUES (?, ?, ?, ?, ?)",
            (issuer["key_prefix"], "j1", "u", past, past),
        )
    identity.check_schedule(now=now)
    assert identity.store._connect().execute("SELECT COUNT(*) FROM jti_replays").fetchone()[0] == 0
