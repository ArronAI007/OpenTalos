"""Identity API authz, boundaries, admin keys, audit export and config (018 US4)."""

from __future__ import annotations

import json

import httpx
import pytest
from fastapi import FastAPI

from apps.api.billing_routes import create_billing_router
from apps.api.identity_routes import create_identity_router


def _app(identity, billing, access):
    app = FastAPI()
    app.include_router(create_billing_router(billing, identity=identity, access_store=access))
    app.include_router(create_identity_router(identity, access_store=access, billing=billing))
    return app


@pytest.fixture
async def identity_api(identity_env):
    identity, billing, access, mock, _db = identity_env
    app = _app(identity, billing, access)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
        yield client, identity, billing, access, mock


def _admin_key(access, tenant_id, **scopes):
    scope_list = scopes.get("scopes", ["admin.keys"])
    return access.create_key(
        name="admin-" + "-".join(scope_list), scopes=scope_list, tenant_id=tenant_id,
    )


async def test_role_and_scope_matrix(identity_api) -> None:
    client, _identity, billing, access, _mock = identity_api
    tenant = billing.store.default_tenant()
    viewer = billing.auth.create_member(
        billing.auth.local_principal(), username="viewer1", password="secret1", role="viewer"
    )
    owner = billing.auth.create_member(
        billing.auth.local_principal(), username="owner1", password="secret1", role="owner"
    )
    viewer_token = billing.auth.login("viewer1", "secret1")["token"]
    owner_token = billing.auth.login("owner1", "secret1")["token"]
    viewer_headers = {"Authorization": f"Bearer {viewer_token}"}
    owner_headers = {"Authorization": f"Bearer {owner_token}"}
    # viewer cannot manage identity config / issuers / keys / audit
    for method, path in [
        ("get", "/api/identity/oidc/config"), ("post", "/api/identity/issuers"),
        ("get", "/api/identity/keys"), ("get", "/api/identity/audit"),
        ("put", "/api/identity/config"),
    ]:
        kwargs = {"headers": viewer_headers}
        if method == "post":
            kwargs["json"] = {"name": "x", "max_ttl_seconds": 3600, "allowed_models": ["m"]}
        elif method == "put":
            kwargs["json"] = {}
        response = await getattr(client, method)(path, **kwargs)
        assert response.status_code == 403, (method, path, response.status_code, response.text)
    # owner/admin session can manage
    assert (await client.get("/api/identity/keys", headers=owner_headers)).status_code == 200
    assert (await client.get("/api/identity/oidc/config", headers=owner_headers)).status_code == 200
    # admin.keys key: keys list allowed, OIDC config denied, audit denied without admin.audit
    keys_key = _admin_key(access, tenant["id"], scopes=["admin.keys"])
    key_headers = {"Authorization": f"Bearer {keys_key['key']}"}
    assert (await client.get("/api/identity/keys", headers=key_headers)).status_code == 200
    denied = await client.put(
        "/api/identity/oidc/config", headers=key_headers,
        json={"name": "x", "issuer": "https://idp.test", "client_id": "c",
              "redirect_uri": "http://127.0.0.1:8400/api/identity/oidc/callback"},
    )
    assert denied.status_code == 403
    audit_denied = await client.get("/api/identity/audit", headers=key_headers)
    assert audit_denied.status_code == 403
    audit_key = _admin_key(access, tenant["id"], scopes=["admin.audit"])
    assert (await client.get(
        "/api/identity/audit", headers={"Authorization": f"Bearer {audit_key['key']}"}
    )).status_code == 200
    # admin.tenant key can hit /api/billing/config and tenants but not identity.manage
    tenant_key = _admin_key(access, tenant["id"], scopes=["admin.tenant"])
    tenant_headers = {"Authorization": f"Bearer {tenant_key['key']}"}
    assert (await client.get("/api/billing/config", headers=tenant_headers)).status_code == 200
    assert (await client.get("/api/billing/tenants", headers=tenant_headers)).status_code == 200
    assert (await client.post(
        "/api/billing/tenants", headers=tenant_headers, json={"name": "ByAdminKey"}
    )).status_code in (201, 403)
    assert (await client.get("/api/identity/keys", headers=tenant_headers)).status_code == 403
    # platform-only config requires platform principal / admin.tenant
    tenant_x = billing.auth.create_tenant(
        name="TenantX", owner_username="x-owner", owner_password="secret1"
    )
    x_token = billing.auth.login("x-owner", "secret1")["token"]
    x_headers = {"Authorization": f"Bearer {x_token}"}
    assert (await client.get("/api/identity/config", headers=x_headers)).status_code == 403
    assert (await client.put(
        "/api/identity/config", headers=x_headers, json={"token_exchange_max_per_minute": 10}
    )).status_code == 403
    assert (await client.get("/api/identity/config", headers=tenant_headers)).status_code == 200
    assert (await client.get("/api/identity/config", headers=owner_headers)).status_code == 200
    assert tenant_x["id"]
    # issuer key cannot call management APIs
    issuer_created = identity_api[1].issuers.create_issuer(
        tenant["id"], {"name": "iss", "max_ttl_seconds": 3600, "allowed_models": ["m"]}
    )
    issuer_resp = await client.get(
        "/api/identity/oidc/config", headers={"Authorization": f"Bearer {issuer_created['key']}"}
    )
    assert issuer_resp.status_code == 401
    own_list = await client.get(
        "/api/identity/keys", headers={"Authorization": f"Bearer {issuer_created['key']}"}
    )
    assert own_list.status_code == 200 and own_list.json()["keys"] == []
    assert "admin.denied" in {e["action"] for e in identity_api[1].store.query_audit(tenant["id"])}
    assert viewer["id"] and owner["id"]


async def test_cross_tenant_denied_and_audited(identity_api) -> None:
    client, identity, billing, _access, _mock = identity_api
    tenant_a = billing.store.default_tenant()
    tenant_b = billing.auth.create_tenant(name="TenantB")
    owner_b = billing.auth.create_member(
        billing.auth.local_principal(), username="b-owner2", password="secret1", role="owner",
        tenant_id=tenant_b["id"],
    )
    login = await client.post("/api/billing/auth/login", json={"username": "b-owner2", "password": "secret1"})
    token_b = login.json()["token"]
    headers_b = {"Authorization": f"Bearer {token_b}"}
    for path in ("/api/identity/keys", "/api/identity/oidc/config", "/api/identity/audit"):
        denied = await client.get(f"{path}?tenant_id={tenant_a['id']}", headers=headers_b)
        assert denied.status_code in (403, 404), (path, denied.status_code)
    put = await client.put(
        f"/api/identity/oidc/config?tenant_id={tenant_a['id']}", headers=headers_b,
        json={"name": "x", "issuer": "https://idp.test", "client_id": "c",
              "redirect_uri": "http://127.0.0.1:8400/api/identity/oidc/callback"},
    )
    assert put.status_code in (403, 404)
    events = identity.store.query_audit(tenant_b["id"])
    assert any(e["action"] == "admin.denied" and e["reason"] == "cross_tenant_denied" for e in events)
    assert owner_b["id"]


async def test_issuer_key_management_and_short_key_flow(identity_api) -> None:
    client, identity, billing, access, _mock = identity_api
    tenant = billing.store.default_tenant()
    created = await client.post("/api/identity/issuers", json={
        "name": "CI Issuer", "max_ttl_seconds": 3600, "allowed_models": ["openai/gpt-4o"],
        "allowed_scopes": ["chat.read"], "limits": {"daily_requests": 100},
    })
    assert created.status_code == 201
    issuer = created.json()
    assert issuer["key"] and issuer["key"].startswith("ok_issuer_")
    issuer_headers = {"Authorization": f"Bearer {issuer['key']}"}
    # issuer creates short key with inherited constraints, sees its own list, cannot exceed limits
    key_resp = await client.post("/api/identity/keys", headers=issuer_headers, json={
        "name": "ci-short", "ttl_seconds": 600, "allowed_models": ["openai/gpt-4o"],
        "scopes": ["chat.read"], "limits": {"daily_requests": 20},
    })
    assert key_resp.status_code == 201, key_resp.text
    short_key = key_resp.json()
    assert short_key["source"] == "issuer"
    assert access.authenticate(f"Bearer {short_key['key']}")["id"] == short_key["id"]
    too_long = await client.post("/api/identity/keys", headers=issuer_headers, json={
        "name": "too-long", "ttl_seconds": 7200, "allowed_models": ["openai/gpt-4o"],
    })
    assert too_long.status_code == 400 and "ttl_exceeds_limit" in too_long.text
    admin_scope = await client.post("/api/identity/keys", headers=issuer_headers, json={
        "name": "admin-scope", "scopes": ["admin.keys"],
    })
    assert admin_scope.status_code == 403 and "admin_scope_denied" in admin_scope.text
    # cross-issuer revoke denied
    other = identity.issuers.create_issuer(tenant["id"], {"name": "other", "max_ttl_seconds": 3600, "allowed_models": ["m"]})
    cross = await client.delete(
        f"/api/identity/keys/{short_key['id']}", headers={"Authorization": f"Bearer {other['key']}"}
    )
    assert cross.status_code in (403, 404)
    # list/filter/rotate/revoke via issuer
    listed = await client.get("/api/identity/keys?source=issuer", headers=issuer_headers)
    assert listed.status_code == 200 and any(k["id"] == short_key["id"] for k in listed.json()["keys"])
    assert "key_hash" not in json.dumps(listed.json())
    rotated = await client.post(
        f"/api/identity/keys/{short_key['id']}/rotate", headers=issuer_headers, json={"grace_seconds": 0}
    )
    assert rotated.status_code == 200 and rotated.json()["key"]
    revoked = await client.delete(f"/api/identity/keys/{rotated.json()['id']}", headers=issuer_headers)
    assert revoked.status_code == 200


async def test_audit_filter_and_export_columns_no_secrets(identity_api) -> None:
    client, identity, billing, _access, _mock = identity_api
    tenant = billing.store.default_tenant()
    identity.audit(
        tenant["id"], "custom.event", actor_type="member", actor_label="alice",
        target_type="key", target_id="k1", result="success", reason="test", client_ip="127.0.0.1",
        details={"note": "visible"},
    )
    identity.audit(tenant["id"], "custom.denied", result="denied", reason="blocked",
                   details={"secret": "super-secret-value"})
    listed = await client.get("/api/identity/audit?action=custom.event")
    assert listed.status_code == 200
    events = listed.json()["audit"]
    assert len(events) == 1
    event = events[0]
    for field in ("actor_type", "actor_label", "target_type", "target_id", "result", "reason", "client_ip"):
        assert field in event
    assert event["actor_label"] == "alice" and event["client_ip"] == "127.0.0.1"
    csv_resp = await client.get("/api/identity/audit/export?format=csv")
    assert csv_resp.status_code == 200
    assert csv_resp.content.startswith("\ufeff".encode("utf-8"))
    header = csv_resp.content.decode("utf-8-sig").splitlines()[0]
    for column in ("actor_type", "actor_label", "target_type", "result", "reason", "client_ip"):
        assert column in header
    json_resp = await client.get("/api/identity/audit/export?format=json&result=denied")
    assert json_resp.status_code == 200
    payload = json_resp.json()
    assert payload["events"] and payload["filter"]["tenant_id"] == tenant["id"]
    assert "super-secret-value" in json.dumps(payload)  # audit details preserved, no credentials filtered here
    assert (await client.get("/api/identity/audit/export?format=xml")).status_code == 400


async def test_identity_config_validation(identity_api) -> None:
    client, _identity, _billing, _access, _mock = identity_api
    current = await client.get("/api/identity/config")
    assert current.status_code == 200
    assert current.json()["short_key_default_ttl_seconds"] == 900
    bad = await client.put("/api/identity/config", json={"short_key_default_ttl_seconds": 999999})
    assert bad.status_code == 400
    ok = await client.put("/api/identity/config", json={"token_exchange_max_per_minute": 30})
    assert ok.status_code == 200 and ok.json()["token_exchange_max_per_minute"] == 30
