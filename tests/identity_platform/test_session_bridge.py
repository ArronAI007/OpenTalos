"""SSO session issuance bridge and identity.manage permission (018 T012)."""

from __future__ import annotations

import datetime

import pytest
from billing_platform.auth import PERMISSIONS, BillingError


def test_identity_manage_only_owner_admin(identity_env) -> None:
    _identity, _billing, _access, _mock, _db = identity_env
    assert "identity.manage" in PERMISSIONS["owner"]
    assert "identity.manage" in PERMISSIONS["admin"]
    for role in ("billing", "member", "viewer"):
        assert "identity.manage" not in PERMISSIONS[role]


def test_issue_session_for_member_uses_policy_ttl(identity_env) -> None:
    identity, billing, _access, mock, _db = identity_env
    tenant = billing.store.default_tenant()
    member = billing.auth.create_member(
        billing.auth.local_principal(), username="sso-session", password="secret1", role="member"
    )
    identity.oidc.update_login_policy(tenant["id"], {"session_ttl_seconds": 180})
    identity.oidc.update_config(tenant["id"], {
        "name": "IdP", "issuer": mock.issuer, "client_id": mock.client_id,
        "client_secret": "secret", "redirect_uri": "http://127.0.0.1:8400/api/identity/oidc/callback",
        "enabled": True,
    })
    external = identity.store.create_identity(tenant["id"], member["id"], mock.issuer.rstrip("/"), "user-1", "alice@example.test")
    session = billing.auth.issue_session_for_member(member["id"], identity_id=external["id"], access_token="tok")
    assert session["token"] and session["member"]["id"] == member["id"]
    expires = datetime.datetime.fromisoformat(session["expires_at"])
    now = datetime.datetime.now(datetime.UTC)
    assert 60 <= (expires - now).total_seconds() <= 240
    principal = billing.auth.authenticate_token(session["token"])
    assert principal["member"]["id"] == member["id"]
    row = billing.store._connect().execute(
        "SELECT identity_id, oidc_access_token FROM member_sessions WHERE member_id = ? ORDER BY created_at DESC LIMIT 1",
        (member["id"],),
    ).fetchone()
    assert row["identity_id"] == external["id"] and row["oidc_access_token"] == "tok"
    # inactive member/tenant cannot get session
    billing.auth.update_member(billing.auth.local_principal(), member["id"], status="disabled")
    with pytest.raises(BillingError):
        billing.auth.issue_session_for_member(member["id"])
