"""Unified admin authentication channels (018 T037)."""

from __future__ import annotations

from types import SimpleNamespace

import pytest
from admin_auth import resolve_admin_principal
from fastapi import HTTPException


class RequestStub:
    def __init__(self, *, headers=None, cookies=None, host="127.0.0.1"):
        self.headers = headers or {}
        self.cookies = cookies or {}
        self.client = SimpleNamespace(host=host)


def test_local_fallback_env_proxy_and_platform_switch(identity_env, monkeypatch) -> None:
    identity, billing, access, _mock, _db = identity_env
    request = RequestStub()
    principal = resolve_admin_principal(billing, access, request)
    assert principal["local"] is True and principal["actor_type"] == "local"
    # proxy headers prevent local fallback
    proxied = RequestStub(headers={"x-forwarded-for": "1.2.3.4"})
    with pytest.raises(HTTPException) as error:
        resolve_admin_principal(billing, access, proxied)
    assert error.value.status_code == 401
    monkeypatch.setenv("OPENTALOS_BILLING_ALLOW_LOCAL_ADMIN", "0")
    with pytest.raises(HTTPException):
        resolve_admin_principal(billing, access, request)
    monkeypatch.setenv("OPENTALOS_BILLING_ALLOW_LOCAL_ADMIN", "1")
    identity.update_config({"local_admin_fallback_enabled": False})
    with pytest.raises(HTTPException):
        resolve_admin_principal(billing, access, request)
    identity.update_config({"local_admin_fallback_enabled": True})
    assert resolve_admin_principal(billing, access, request)["local"] is True


def test_session_admin_key_issuer_and_cookie_channels(identity_env) -> None:
    identity, billing, access, _mock, _db = identity_env
    tenant = billing.store.default_tenant()
    billing.auth.create_member(
        billing.auth.local_principal(), username="admin1", password="secret1", role="admin"
    )
    session = billing.auth.login("admin1", "secret1")
    headers = {"authorization": f"Bearer {session['token']}"}
    principal = resolve_admin_principal(billing, access, RequestStub(headers=headers))
    assert principal["kind"] == "session" and principal["role"] == "admin"
    assert "identity.manage" in principal["permissions"]
    cookie_principal = resolve_admin_principal(
        billing, access, RequestStub(cookies={"opentalos_billing_session": session["token"]})
    )
    assert cookie_principal["member_id"] == principal["member_id"]
    # admin.keys key
    key = access.create_key(name="admin-auth", scopes=["admin.keys", "admin.audit"], tenant_id=tenant["id"])
    key_principal = resolve_admin_principal(
        billing, access, RequestStub(headers={"authorization": f"Bearer {key['key']}"})
    )
    assert key_principal["kind"] == "admin_key" and "admin.audit" in key_principal["scopes"]
    # issuer key cannot access management
    issuer = identity.issuers.create_issuer(tenant["id"], {
        "name": "admin-auth-issuer", "max_ttl_seconds": 3600, "allowed_models": ["m"],
    })
    with pytest.raises(HTTPException) as issuer_error:
        resolve_admin_principal(
            billing, access, RequestStub(headers={"authorization": f"Bearer {issuer['key']}"})
        )
    assert issuer_error.value.status_code == 401
    # expired admin key rejected
    import datetime

    past = (datetime.datetime.now(datetime.UTC) - datetime.timedelta(seconds=5)).isoformat()
    with access._connect() as connection:
        connection.execute("UPDATE gateway_keys SET expires_at = ? WHERE id = ?", (past, key["id"]))
    with pytest.raises(HTTPException):
        resolve_admin_principal(
            billing, access, RequestStub(headers={"authorization": f"Bearer {key['key']}"})
        )
    # missing credentials with non-local host -> 401
    with pytest.raises(HTTPException):
        resolve_admin_principal(billing, access, RequestStub(host="203.0.113.5"))
