"""Auth/tenant/member API contract tests (017 US1 T013/T017)."""

from __future__ import annotations

import httpx
import pytest
from fastapi import FastAPI

from apps.api.billing_routes import create_billing_router
from billing_platform.service import BillingService
from model_platform.control_plane import ControlPlaneStore


@pytest.fixture
def billing_app(tmp_path):
    db_path = tmp_path / "chat.db"
    control_store = ControlPlaneStore(db_path)
    billing = BillingService(db_path, control_store=control_store)
    app = FastAPI()
    app.include_router(create_billing_router(billing))
    return app, billing


@pytest.fixture
async def client(billing_app):
    app, _ = billing_app
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as value:
        yield value


async def test_login_logout_and_errors(client, billing_app) -> None:
    _app, billing = billing_app
    billing.auth.create_tenant(name="Acme", owner_username="alice", owner_password="secret1")
    bad = await client.post("/api/billing/auth/login", json={"username": "alice", "password": "wrong"})
    assert bad.status_code == 401 and "invalid credentials" in bad.json()["detail"]
    ok = await client.post("/api/billing/auth/login", json={"username": "alice", "password": "secret1"})
    assert ok.status_code == 200 and ok.json()["token"]
    token = ok.json()["token"]
    me = await client.get("/api/billing/auth/me", headers={"Authorization": f"Bearer {token}"})
    assert me.status_code == 200 and me.json()["role"] == "owner" and me.json()["local"] is False
    out = await client.post("/api/billing/auth/logout", headers={"Authorization": f"Bearer {token}"})
    assert out.status_code == 200
    revoked = await client.get("/api/billing/auth/me", headers={"Authorization": f"Bearer {token}"})
    assert revoked.status_code == 401


async def test_tenant_member_crud_and_cross_tenant_protection(client) -> None:
    created = await client.post(
        "/api/billing/tenants",
        json={"name": "TenantA", "currency": "USD", "owner_username": "a-owner", "owner_password": "secret1"},
    )
    assert created.status_code == 201
    tenant_a = created.json()
    # create second tenant without owner, platform admin adds owner
    created_b = await client.post("/api/billing/tenants", json={"name": "TenantB"})
    tenant_b = created_b.json()
    add_owner = await client.post(
        "/api/billing/members",
        json={"username": "b-owner", "password": "secret1", "role": "owner", "tenant_id": tenant_b["id"]},
    )
    assert add_owner.status_code == 201
    token_a = (await client.post("/api/billing/auth/login", json={"username": "a-owner", "password": "secret1"})).json()["token"]
    token_b = (await client.post("/api/billing/auth/login", json={"username": "b-owner", "password": "secret1"})).json()["token"]
    headers_a = {"Authorization": f"Bearer {token_a}"}
    headers_b = {"Authorization": f"Bearer {token_b}"}
    # cross-tenant tenant patch denied
    patch = await client.patch(f"/api/billing/tenants/{tenant_a['id']}", json={"name": "hacked"}, headers=headers_b)
    assert patch.status_code in (403, 404)
    # cross-tenant member creation denied
    cross_member = await client.post(
        "/api/billing/members",
        json={"username": "eve", "password": "secret2", "role": "member", "tenant_id": tenant_a["id"]},
        headers=headers_b,
    )
    assert cross_member.status_code == 403
    # own members only
    members_b = await client.get("/api/billing/members", headers=headers_b)
    assert [m["username"] for m in members_b.json()["members"]] == ["b-owner"]
    # owner A creates member; member cannot create members
    member = await client.post(
        "/api/billing/members",
        json={"username": "a-viewer", "password": "secret2", "role": "viewer"},
        headers=headers_a,
    )
    assert member.status_code == 201
    token_v = (await client.post("/api/billing/auth/login", json={"username": "a-viewer", "password": "secret2"})).json()["token"]
    denied = await client.post(
        "/api/billing/members",
        json={"username": "evil1", "password": "secret3", "role": "member"},
        headers={"Authorization": f"Bearer {token_v}"},
    )
    assert denied.status_code == 403
    # response never leaks password_hash
    assert "password_hash" not in members_b.text


async def test_local_admin_fallback_can_be_disabled_or_blocked_for_proxies(client, monkeypatch) -> None:
    monkeypatch.setenv("OPENTALOS_BILLING_ALLOW_LOCAL_ADMIN", "0")
    denied = await client.get("/api/billing/auth/me")
    assert denied.status_code == 401
    monkeypatch.setenv("OPENTALOS_BILLING_ALLOW_LOCAL_ADMIN", "1")
    proxied = await client.get("/api/billing/auth/me", headers={"X-Forwarded-For": "203.0.113.9"})
    assert proxied.status_code == 401
    allowed = await client.get("/api/billing/auth/me")
    assert allowed.status_code == 200


async def test_login_sets_httponly_cookie_and_logout_clears(client, billing_app) -> None:
    _app, billing = billing_app
    billing.auth.create_tenant(name="CookieCo", owner_username="cookie-owner", owner_password="secret1")
    login = await client.post(
        "/api/billing/auth/login", json={"username": "cookie-owner", "password": "secret1"}
    )
    assert login.status_code == 200
    set_cookie = login.headers.get("set-cookie", "")
    assert "opentalos_billing_session=" in set_cookie
    assert "HttpOnly" in set_cookie and "SameSite=strict" in set_cookie.replace("samesite", "SameSite")
    # cookie alone authenticates as the member (not local admin)
    me = await client.get("/api/billing/auth/me")
    assert me.status_code == 200
    payload = me.json()
    assert payload["local"] is False and payload["member"]["username"] == "cookie-owner"
    out = await client.post("/api/billing/auth/logout")
    assert out.status_code == 200
    assert "opentalos_billing_session=" in out.headers.get("set-cookie", "")


async def test_audit_endpoint_lists_tenant_events(client, billing_app) -> None:
    _app, billing = billing_app
    billing.auth.create_member(
        billing.auth.local_principal(), username="audit-owner", password="secret1", role="admin"
    )
    response = await client.get("/api/billing/audit")
    assert response.status_code == 200
    actions = [item["action"] for item in response.json()["audit"]]
    assert "member.create" in actions
    assert all("password_hash" not in str(item) for item in response.json()["audit"])
