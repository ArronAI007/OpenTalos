"""OIDC HTTP login flow, cookie session, policy and recheck (018 US1 routes)."""

from __future__ import annotations

import datetime
from urllib.parse import parse_qs, urlparse

import httpx
import pytest
from fastapi import FastAPI

from apps.api.billing_routes import create_billing_router
from apps.api.identity_routes import create_identity_router


@pytest.fixture
async def oidc_api(identity_env):
    identity, billing, access, mock, _db = identity_env
    app = FastAPI()
    app.include_router(create_billing_router(billing, identity=identity, access_store=access))
    app.include_router(create_identity_router(identity, access_store=access, billing=billing))
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://127.0.0.1:8400"
    ) as client:
        yield client, identity, billing, access, mock


def _provider(mock, **overrides):
    data = {
        "name": "Corp SSO", "issuer": mock.issuer, "client_id": mock.client_id,
        "client_secret": "top-secret", "redirect_uri": "http://127.0.0.1:8400/api/identity/oidc/callback",
        "scopes": "openid profile email", "enabled": True,
    }
    data.update(overrides)
    return data


async def test_oidc_config_secret_and_validation(oidc_api) -> None:
    client, identity, _billing, _access, mock = oidc_api
    empty = await client.get("/api/identity/oidc/config")
    assert empty.status_code == 200 and empty.json()["enabled"] is False
    # invalid configs
    bad_cases = [
        _provider(mock, role_mapping=[{"claim": "groups", "contains": "x", "role": "owner"}]),
        _provider(mock, default_role="admin", max_auto_role="member"),
        _provider(mock, token_auth_method="none", client_secret="secret"),
        _provider(mock, issuer="ftp://bad"),
        _provider(mock, scopes="profile email"),
    ]
    for payload in bad_cases:
        response = await client.put("/api/identity/oidc/config", json=payload)
        assert response.status_code == 400 and "invalid_oidc_config" in response.text, response.text
    saved = await client.put("/api/identity/oidc/config", json=_provider(mock))
    assert saved.status_code == 200, saved.text
    provider = saved.json()["provider"]
    assert provider["client_secret_set"] is True
    assert "client_secret" not in provider and "top-secret" not in saved.text
    # empty incoming secret keeps existing
    kept = await client.put("/api/identity/oidc/config", json=_provider(mock, client_secret="", name="Corp SSO 2"))
    assert kept.status_code == 200 and kept.json()["provider"]["client_secret_set"] is True
    raw = identity.store.get_provider_by_tenant(identity.billing.default_tenant_id())
    assert identity.store.get_provider_raw(raw["id"])["client_secret"] == "top-secret"
    # clear secret requires method matching
    cleared = await client.put("/api/identity/oidc/config", json={
        **_provider(mock, client_secret=""), "clear_client_secret": True,
    })
    assert cleared.status_code == 200 and cleared.json()["provider"]["client_secret_set"] is False
    # none method now allowed without secret
    cleared_none = await client.put("/api/identity/oidc/config", json={
        **_provider(mock, client_secret="", token_auth_method="none"), "clear_client_secret": True,
    })
    assert cleared_none.status_code == 200
    audits = identity.store.query_audit(identity.billing.default_tenant_id())
    assert any(a["action"] == "oidc.config.update" for a in audits)
    assert "top-secret" not in str([a for a in audits if a["action"] == "oidc.config.update"])


async def test_login_policy_constraints_and_sso_enforcement(oidc_api) -> None:
    client, _identity, billing, _access, mock = oidc_api
    tenant = billing.store.default_tenant()
    await client.put("/api/identity/oidc/config", json=_provider(mock))
    # invalid recheck interval
    bad = await client.put("/api/identity/oidc/login-policy", json={"session_recheck_seconds": 5})
    assert bad.status_code == 400
    zero = await client.put("/api/identity/oidc/login-policy", json={"session_recheck_seconds": 0})
    assert zero.status_code == 400
    member = billing.auth.create_member(
        billing.auth.local_principal(), username="sso-member", password="secret1", role="member"
    )
    billing.auth.create_member(
        billing.auth.local_principal(), username="sso-owner2", password="secret1", role="owner"
    )
    ok = await client.put("/api/identity/oidc/login-policy", json={
        "enforce_sso": True, "allow_local_password": False, "allow_local_admin_fallback": True,
        "session_recheck_seconds": 120, "recheck_strict": False,
    })
    assert ok.status_code == 200
    denied = await client.post("/api/billing/auth/login", json={"username": "sso-member", "password": "secret1"})
    assert denied.status_code == 403
    assert "sso_required" in denied.text
    # emergency fallback: owner of default tenant still can login locally
    owner_login = await client.post("/api/billing/auth/login", json={"username": "sso-owner2", "password": "secret1"})
    assert owner_login.status_code == 200
    owner_token = owner_login.json()["token"]
    # disabling fallback blocks even owner on local login (if policy allow_local_admin_fallback false)
    policy_off = await client.put("/api/identity/oidc/login-policy", json={"allow_local_admin_fallback": False})
    assert policy_off.status_code == 200
    blocked = await client.post("/api/billing/auth/login", json={"username": "sso-owner2", "password": "secret1"})
    assert blocked.status_code == 403
    # platform config local fallback kill-switch blocks local fallback on loopback requests
    await client.put("/api/identity/oidc/login-policy", json={"allow_local_admin_fallback": True})
    await client.put("/api/identity/config", json={"local_admin_fallback_enabled": False})
    client.cookies.clear()
    no_local = await client.get("/api/billing/auth/me")
    assert no_local.status_code == 401
    restored = await client.put(
        "/api/identity/config",
        headers={"Authorization": f"Bearer {owner_token}"},
        json={"local_admin_fallback_enabled": True},
    )
    assert restored.status_code == 200
    assert (await client.get("/api/billing/auth/me")).status_code == 200
    assert tenant and member


async def test_full_sso_login_json_cookie_redirect_and_errors(oidc_api) -> None:
    client, identity, billing, _access, mock = oidc_api
    tenant = billing.store.default_tenant()
    await client.put("/api/identity/oidc/config", json=_provider(mock))
    # status public without secrets
    status_resp = await client.get("/api/identity/oidc/status")
    assert status_resp.status_code == 200
    assert status_resp.json() == {"enabled": True, "provider_name": "Corp SSO", "start_url": "/api/identity/oidc/start"}
    # start returns PKCE authorize URL and whitelists return_to
    start = await client.post("/api/identity/oidc/start", json={"return_to": "https://evil.test/x"})
    assert start.status_code == 200
    body = start.json()
    parsed = urlparse(body["authorization_url"])
    params = parse_qs(parsed.query)
    assert parsed.scheme == "https" and params["code_challenge_method"] == ["S256"]
    assert params["state"] == [body["state"]] and params["nonce"]
    mock.nonce = params["nonce"][0]
    callback = await client.get(
        "/api/identity/oidc/callback", params={"code": "auth-code", "state": body["state"], "format": "json"}
    )
    assert callback.status_code == 200, callback.text
    session = callback.json()
    assert session["token"] and session["member"]["username"]
    assert "top-secret" not in callback.text and "access-token-1" not in callback.text
    assert "opentalos_billing_session" in callback.headers.get("set-cookie", "")
    assert mock.token_requests and mock.token_requests[-1]["code_verifier"]
    token_headers = {"Authorization": f"Bearer {session['token']}"}
    me = await client.get("/api/billing/auth/me", headers=token_headers)
    assert me.status_code == 200 and me.json()["role"] == "viewer"
    assert any(e["action"] == "login.sso" for e in identity.store.query_audit(tenant["id"]))
    # state single-use
    replay = await client.get(
        "/api/identity/oidc/callback", params={"code": "auth-code", "state": body["state"], "format": "json"}
    )
    assert replay.status_code == 400 and "invalid_state" in replay.text
    # browser redirect uses return_to fallback and session cookie
    start2 = await client.post("/api/identity/oidc/start", json={"return_to": "/billing"})
    up2 = urlparse(start2.json()["authorization_url"])
    mock.nonce = parse_qs(up2.query)["nonce"][0]
    redirect = await client.get(
        "/api/identity/oidc/callback",
        params={"code": "auth-code", "state": start2.json()["state"]},
        headers={"Accept": "text/html"},
    )
    assert redirect.status_code == 302 and redirect.headers["location"].startswith("/billing?sso=ok")
    assert "opentalos_billing_session" in redirect.headers.get("set-cookie", "")
    # provider error callback -> redirect with sso_error
    start3 = await client.post("/api/identity/oidc/start", json={"return_to": "/billing"})
    errored = await client.get(
        "/api/identity/oidc/callback",
        params={"error": "access_denied", "state": start3.json()["state"]},
    )
    assert errored.status_code == 302 and "sso_error=login_cancelled" in errored.headers["location"]
    # userinfo recheck revokes session after interval or force recheck
    with billing.store._connect() as connection:
        connection.execute(
            "UPDATE member_sessions SET last_recheck_at = ?",
            ((datetime.datetime.now(datetime.UTC) - datetime.timedelta(hours=1)).isoformat(),),
        )
    mock.userinfo_status = 401
    revoked = await client.get("/api/billing/auth/me", headers=token_headers)
    assert revoked.status_code == 401 and ("session_revoked" in revoked.text or "revoked" in revoked.text)


async def test_provider_unreachable_and_no_provider(oidc_api) -> None:
    client, _identity, _billing, _access, mock = oidc_api
    no_config = await client.post("/api/identity/oidc/start", json={})
    assert no_config.status_code == 400 and "oidc_not_configured" in no_config.text
    await client.put("/api/identity/oidc/config", json=_provider(mock))
    mock.discovery_enabled = False
    failed = await client.post("/api/identity/oidc/start", json={})
    assert failed.status_code in (400, 502, 503)
