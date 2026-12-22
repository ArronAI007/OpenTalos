"""Audit filtering, export whitelist and redaction (018 T039)."""

from __future__ import annotations

import datetime
import json

import httpx
import pytest
from fastapi import FastAPI

from apps.api.identity_routes import create_identity_router


@pytest.fixture
async def audit_api(identity_env):
    identity, billing, access, mock, _db = identity_env
    app = FastAPI()
    app.include_router(create_identity_router(identity, access_store=access, billing=billing))
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
        yield client, identity, billing, access, mock


async def test_audit_export_redacts_credentials_and_filters(audit_api) -> None:
    client, identity, billing, access, mock = audit_api
    tenant = billing.store.default_tenant()
    identity.oidc.update_config(tenant["id"], {
        "name": "Audit IdP", "issuer": mock.issuer, "client_id": mock.client_id,
        "client_secret": "AUDIT-CLIENT-SECRET", "redirect_uri": "http://127.0.0.1:8400/api/identity/oidc/callback",
        "enabled": True,
    })
    issuer = identity.issuers.create_issuer(tenant["id"], {
        "name": "audit-issuer", "max_ttl_seconds": 3600, "allowed_models": ["m"], "allowed_scopes": ["chat.read"],
    })
    key = identity.issuers.create_short_key(tenant["id"], {
        "name": "audit-key", "ttl_seconds": 600,
    }, issuer_id=issuer["id"])
    secret_values = [issuer["key"], key["key"], "AUDIT-CLIENT-SECRET"]
    all_events = identity.store.query_audit(tenant["id"])
    assert any(e["action"] == "issuer.created" for e in all_events)
    assert any(e["action"] == "key.issued" for e in all_events)
    identity.audit(tenant["id"], "token_exchange.denied", actor_type="oidc", result="denied",
                   reason="replay_detected", client_ip="127.0.0.1")
    for path in (
        "/api/identity/audit",
        "/api/identity/audit/export?format=csv",
        "/api/identity/audit/export?format=json",
    ):
        response = await client.get(path)
        assert response.status_code == 200, (path, response.text)
        for secret in secret_values:
            assert secret not in response.text, (path, secret)
    # filtering by action/result/actor_type
    json_resp = await client.get(
        "/api/identity/audit/export?format=json&action=token_exchange.denied&result=denied&actor_type=oidc"
    )
    events = json_resp.json()["events"]
    assert len(events) == 1 and events[0]["reason"] == "replay_detected"
    future = (datetime.datetime.now(datetime.UTC) + datetime.timedelta(hours=1)).isoformat()
    future_resp = await client.get("/api/identity/audit", params={"from": future})
    assert future_resp.json()["audit"] == []
    # viewer cannot export/read audit
    billing.auth.create_member(
        billing.auth.local_principal(), username="audit-viewer", password="secret1", role="viewer"
    )
    viewer_token = billing.auth.login("audit-viewer", "secret1")["token"]
    viewer_headers = {"Authorization": f"Bearer {viewer_token}"}
    assert (await client.get("/api/identity/audit", headers=viewer_headers)).status_code == 403
    assert (await client.get(
        "/api/identity/audit/export?format=csv", headers=viewer_headers
    )).status_code == 403
    csv_resp = await client.get("/api/identity/audit/export?format=csv")
    assert csv_resp.headers["content-type"].startswith("text/csv")
    assert "attachment" in csv_resp.headers["content-disposition"]
    assert csv_resp.content.startswith(b"\xef\xbb\xbf")
    assert "created_at,tenant_id,actor_type" in csv_resp.content.decode("utf-8-sig")
    assert access.local_principal()["local"] is True
    assert "AUDIT-CLIENT-SECRET" not in json.dumps(json_resp.json())
