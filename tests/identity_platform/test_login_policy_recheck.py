"""Login policy enforcement and OIDC session recheck (018 T016)."""

from __future__ import annotations

import datetime

import pytest
from billing_platform.auth import BillingError


def _provider(identity, billing, mock):
    identity.oidc.update_config(billing.store.default_tenant()["id"], {
        "name": "IdP", "issuer": mock.issuer, "client_id": mock.client_id,
        "client_secret": "secret", "redirect_uri": "http://127.0.0.1:8400/api/identity/oidc/callback",
        "enabled": True,
        "role_mapping": [{"claim": "groups", "contains": "admins", "role": "admin"}],
        "max_auto_role": "admin",
    })
    return identity.store.get_provider_by_tenant(billing.store.default_tenant()["id"])


def _session(identity, billing, mock, subject="user-1"):
    tenant = billing.store.default_tenant()
    provider = _provider(identity, billing, mock)
    external, member, _role = identity.resolver.resolve(provider, {
        "sub": subject, "email": "a@corp.test", "preferred_username": "a-user", "groups": [],
    })
    session = billing.auth.issue_session_for_member(
        member["id"], identity_id=external["id"], access_token="access-token-1", actor_type="oidc"
    )
    return tenant, provider, external, member, session


def test_enforce_sso_and_emergency_fallback(identity_env) -> None:
    identity, billing, _access, _mock, _db = identity_env
    tenant = billing.store.default_tenant()
    member = billing.auth.create_member(
        billing.auth.local_principal(), username="local-member", password="secret1", role="member"
    )
    owner = billing.auth.create_member(
        billing.auth.local_principal(), username="local-owner", password="secret1", role="owner"
    )
    identity.oidc.update_login_policy(tenant["id"], {
        "enforce_sso": True, "allow_local_password": False, "allow_local_admin_fallback": True,
    })
    with pytest.raises(BillingError) as denied:
        billing.auth.login("local-member", "secret1", local_request=True)
    assert denied.value.status_code == 403 and denied.value.code == "sso_required"
    # owner/default tenant local fallback still allowed
    assert billing.auth.login("local-owner", "secret1", local_request=True)["token"]
    # policy disabling fallback blocks owner too
    identity.oidc.update_login_policy(tenant["id"], {"allow_local_admin_fallback": False})
    with pytest.raises(BillingError) as denied_owner:
        billing.auth.login("local-owner", "secret1", local_request=True)
    assert denied_owner.value.status_code == 403
    # local password toggle denies even with enforce_sso false
    identity.oidc.update_login_policy(tenant["id"], {
        "enforce_sso": False, "allow_local_password": False, "allow_local_admin_fallback": True,
    })
    with pytest.raises(BillingError):
        billing.auth.login("local-member", "secret1")
    assert member["id"] and owner["id"]


def test_recheck_interval_role_change_and_idp_failures(identity_env) -> None:
    identity, billing, _access, mock, _db = identity_env
    tenant, _provider_row, _external, member, session = _session(identity, billing, mock)
    # within interval (300s) no userinfo call
    mock.userinfo_calls = 0
    token = session["token"]
    assert billing.auth.authenticate_token(token)["member"]["id"] == member["id"]
    # force recheck picks up mapped role change to admin
    mock.userinfo_claims = {"groups": ["admins"]}
    principal = billing.auth.authenticate_token(token, force_recheck=True)
    assert principal["role"] == "admin"
    assert any(a["action"] == "oidc.role_updated" for a in identity.store.query_audit(tenant["id"]))
    # expired recheck interval triggers; IdP 401 revokes session
    with billing.store._connect() as connection:
        connection.execute(
            "UPDATE member_sessions SET last_recheck_at = ? WHERE member_id = ?",
            ((datetime.datetime.now(datetime.UTC) - datetime.timedelta(hours=1)).isoformat(), member["id"]),
        )
    mock.userinfo_status = 401
    with pytest.raises(BillingError) as revoked:
        billing.auth.authenticate_token(token)
    assert revoked.value.code == "session_revoked"
    assert any(
        a["action"] == "login.denied" and a["reason"] == "session_revoked"
        for a in identity.store.query_audit(tenant["id"])
    )


def test_recheck_grace_vs_strict_when_idp_down(identity_env) -> None:
    identity, billing, _access, mock, _db = identity_env
    tenant, _provider_row, _external, member, session = _session(identity, billing, mock)
    identity.oidc.update_login_policy(tenant["id"], {"recheck_strict": False})
    mock.userinfo_status = 503
    # grace: session remains valid when IdP is unavailable/errors non-auth
    assert billing.auth.authenticate_token(session["token"], force_recheck=True)["member"]["id"] == member["id"]
    identity.oidc.update_login_policy(tenant["id"], {"recheck_strict": True})
    with pytest.raises(BillingError) as strict:
        billing.auth.authenticate_token(session["token"], force_recheck=True)
    assert strict.value.code == "recheck_failed" and strict.value.status_code == 503
    # missing userinfo sub mismatch revokes
    identity.oidc.update_login_policy(tenant["id"], {"recheck_strict": False})
    mock.userinfo_status = 200
    mock.userinfo_claims = {"sub": "someone-else"}
    with pytest.raises(BillingError) as mismatch:
        billing.auth.authenticate_token(session["token"], force_recheck=True)
    assert mismatch.value.code == "session_revoked"
