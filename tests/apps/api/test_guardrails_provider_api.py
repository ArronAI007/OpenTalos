"""Guardrail provider API contract tests (020 US4 T027)."""

from __future__ import annotations

import httpx
import pytest
from fastapi import FastAPI

from apps.api.guardrail_routes import create_guardrail_router


@pytest.fixture
async def provider_api(guardrail_env):
    guardrail, billing, access, privacy, _plugins, _db = guardrail_env
    guardrail.provider_client.resolver = lambda host, port: ["93.184.216.34"]
    app = FastAPI()
    app.include_router(create_guardrail_router(guardrail, billing=billing, access_store=access))
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
        yield client, guardrail, billing, access, privacy


async def test_provider_api_contract_consent_credentials_and_permissions(provider_api) -> None:
    client, guardrail, billing, access, _privacy = provider_api
    tenant = billing.store.default_tenant()
    empty = await client.get("/api/guardrails/provider")
    assert empty.status_code == 200 and empty.json()["enabled"] is False
    assert empty.json()["credential_set"] is False
    # invalid URL/plugin/unknown fields
    for payload in (
        {"provider_name": "Bad", "provider_type": "http", "endpoint": "http://127.0.0.1/x", "enabled": True, "outbound_ack": True},
        {"provider_name": "Bad", "provider_type": "plugin", "plugin_id": "missing", "enabled": True, "outbound_ack": True},
        {"provider_name": "Bad", "provider_type": "http", "endpoint": "https://ok.example.test/x", "enabled": True, "outbound_ack": True, "unknown": 1},
    ):
        response = await client.put("/api/guardrails/provider", json=payload)
        assert response.status_code == 400 and "invalid_guardrail_provider" in response.text, response.text
    # outbound ack required to enable
    no_ack = await client.put("/api/guardrails/provider", json={
        "provider_name": "Mock", "provider_type": "http", "endpoint": "https://mod.example.test/check",
        "enabled": True, "outbound_ack": False,
    })
    assert no_ack.status_code == 400 and "outbound_ack_required" in no_ack.text
    # raw consent required
    no_raw = await client.put("/api/guardrails/provider", json={
        "provider_name": "Mock", "provider_type": "http", "endpoint": "https://mod.example.test/check",
        "enabled": True, "outbound_ack": True, "send_raw_content": True, "confirm_send_raw": False,
    })
    assert no_raw.status_code == 400 and "raw_consent_required" in no_raw.text
    saved = await client.put("/api/guardrails/provider", json={
        "provider_name": "Mock", "provider_type": "http", "endpoint": "https://mod.example.test/check",
        "credential": "super-secret-provider-key", "enabled": True, "outbound_ack": True,
        "timeout_seconds": 5, "confidence_threshold": 0.5, "send_raw_content": False,
    })
    assert saved.status_code == 200, saved.text
    assert saved.json()["credential_set"] is True and saved.json()["enabled"] is True
    assert "super-secret-provider-key" not in saved.text and "credential_encrypted" not in saved.text
    # rename preserves credential; clear_credential clears
    renamed = await client.put("/api/guardrails/provider", json={"provider_name": "Renamed"})
    assert renamed.status_code == 200 and renamed.json()["provider_name"] == "Renamed"
    assert renamed.json()["credential_set"] is True
    cleared = await client.put("/api/guardrails/provider", json={"clear_credential": True})
    assert cleared.status_code == 200 and cleared.json()["credential_set"] is False
    # raw consent grant + revoke audit
    raw = await client.put("/api/guardrails/provider", json={
        "send_raw_content": True, "confirm_send_raw": True,
    })
    assert raw.status_code == 200 and raw.json()["send_raw_content"] is True
    assert raw.json()["raw_ack_by_member_id"] is not None
    revoked = await client.put("/api/guardrails/provider", json={"send_raw_content": False})
    assert revoked.status_code == 200 and revoked.json()["raw_ack_by_member_id"] is None
    with billing.store._connect() as connection:
        audit_rows = connection.execute(
            "SELECT action, details FROM tenant_audit_log WHERE tenant_id = ?", (tenant["id"],)
        ).fetchall()
    actions = [row["action"] for row in audit_rows]
    assert "guardrail.provider.updated" in actions
    assert "guardrail.provider.raw_consent_granted" in actions
    assert "guardrail.provider.raw_consent_revoked" in actions
    assert all("super-secret-provider-key" not in row["details"] for row in audit_rows)
    # viewer GET allowed, PUT forbidden; cross tenant 404
    billing.auth.create_member(
        billing.auth.local_principal(), username="p-viewer", password="secret1", role="viewer"
    )
    viewer_token = billing.auth.login("p-viewer", "secret1")["token"]
    viewer_headers = {"Authorization": f"Bearer {viewer_token}"}
    assert (await client.get("/api/guardrails/provider", headers=viewer_headers)).status_code == 200
    assert (await client.put(
        "/api/guardrails/provider", headers=viewer_headers, json={"provider_name": "X"}
    )).status_code == 403
    other = billing.auth.create_tenant(name="OtherProvider", owner_username="p-owner", owner_password="secret1")
    other_token = billing.auth.login("p-owner", "secret1")["token"]
    cross = await client.get(
        f"/api/guardrails/provider?tenant_id={tenant['id']}",
        headers={"Authorization": f"Bearer {other_token}"},
    )
    assert cross.status_code == 404
    # platform disable rejects provider saves
    assert (await client.put("/api/guardrails/config", json={"external_provider_allowed": False})).status_code == 200
    disabled = await client.put("/api/guardrails/provider", json={"provider_name": "No"})
    assert disabled.status_code == 403 and "external_provider_disabled" in disabled.text
    assert (await client.put("/api/guardrails/config", json={"external_provider_allowed": True})).status_code == 200
    deleted = await client.delete("/api/guardrails/provider")
    assert deleted.status_code == 200
    assert (await client.delete("/api/guardrails/provider")).status_code == 404
    assert guardrail and access and other["id"]
