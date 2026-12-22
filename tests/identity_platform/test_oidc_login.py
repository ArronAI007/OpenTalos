"""OIDC config, login flow, identities, policy and recheck (018 US1)."""

from __future__ import annotations

import pytest
from billing_platform.auth import BillingError

REDIRECT = "http://127.0.0.1:8400/api/identity/oidc/callback"


def _config(tenant_id: str, **overrides):
    data = {
        "name": "Test SSO", "issuer": "https://idp.test", "client_id": "opentalos",
        "client_secret": "super-secret", "redirect_uri": REDIRECT,
        "role_mapping": [{"claim": "groups", "contains": "admins", "role": "admin"}],
        "max_auto_role": "member", "default_role": "viewer", "provisioning_mode": "auto_create",
        "enabled": True,
    }
    data.update(overrides)
    return data


def _tenant(identity_env):
    identity, billing, _access, _mock, _db = identity_env
    tenant = billing.auth.create_tenant(name="Acme", owner_username="acme-owner", owner_password="secret1")
    return identity, billing, tenant


def _login(identity, mock_oidc, tenant_id, claims=None):
    _ = identity.billing
    start = identity.oidc.start_login(tenant_id)
    state = start["state"]
    tx = identity.store.get_transaction(state)
    mock_oidc.nonce = tx["nonce"]
    if claims:
        mock_oidc.claims = claims
    return identity.oidc.callback(code="auth-code-1", state=state)


def test_config_validation_secret_write_only_and_clear(identity_env) -> None:
    identity, _billing, tenant = _tenant(identity_env)
    config = identity.oidc.update_config(tenant["id"], _config(tenant["id"]))
    assert config["enabled"] is True
    provider = config["provider"]
    assert provider["client_secret_set"] is True and "client_secret" not in provider
    # update without secret keeps secret; clear_client_secret clears
    identity.oidc.update_config(tenant["id"], _config(tenant["id"], name="Renamed"))
    assert identity.store.get_provider_raw(provider["id"])["client_secret"] == "super-secret"
    identity.oidc.update_config(tenant["id"], _config(tenant["id"], clear_client_secret=True))
    assert identity.store.get_provider_raw(provider["id"])["client_secret"] is None
    # token_auth_method=none with secret is rejected
    with pytest.raises(BillingError) as bad:
        identity.oidc.update_config(tenant["id"], _config(tenant["id"], token_auth_method="none", client_secret="x"))
    assert bad.value.code == "invalid_oidc_config"
    # role constraints
    with pytest.raises(BillingError):
        identity.oidc.update_config(tenant["id"], _config(tenant["id"], default_role="admin", max_auto_role="member"))
    with pytest.raises(BillingError):
        identity.oidc.update_config(tenant["id"], _config(tenant["id"], role_mapping=[{"claim": "groups", "contains": "x", "role": "owner"}]))
    # single provider per tenant is overwritten not duplicated
    assert len(identity.store.list_providers()) == 1
    # secret never in audit
    audits = identity.store.query_audit(tenant["id"])
    assert "super-secret" not in str(audits)


def test_login_flow_auto_create_role_cap_and_repeat_login(identity_env) -> None:
    identity, billing, tenant = _tenant(identity_env)
    identity.oidc.update_config(tenant["id"], _config(tenant["id"]))
    result = _login(identity, identity_env[3], tenant["id"], claims={"groups": ["admins"], "preferred_username": "alice"})
    session = result["session"]
    assert session["member"]["username"] == "alice"
    # admin group mapped but capped by max_auto_role=member
    assert session["member"]["role"] == "member"
    assert session["tenant"]["id"] == tenant["id"]
    identity_obj = identity.store.get_identity_by_subject(tenant["id"], "https://idp.test", "user-1")
    assert identity_obj is not None and identity_obj["member_id"] == session["member"]["id"]
    # repeat login doesn't duplicate member
    member_count = len(billing.auth.list_members(tenant["id"]))
    again = _login(identity, identity_env[3], tenant["id"])
    assert again["session"]["member"]["id"] == session["member"]["id"]
    assert len(billing.auth.list_members(tenant["id"])) == member_count
    # token endpoint received PKCE verifier and redirect uri
    request = identity_env[3].token_requests[-1]
    assert request.get("grant_type") == "authorization_code"
    assert request.get("code") == "auth-code-1"
    assert request.get("code_verifier")
    assert request.get("redirect_uri") == REDIRECT


def test_state_replay_expiry_error_callback_and_token_errors(identity_env) -> None:
    identity, _billing, tenant = _tenant(identity_env)
    mock = identity_env[3]
    identity.oidc.update_config(tenant["id"], _config(tenant["id"]))
    start = identity.oidc.start_login(tenant["id"])
    state = start["state"]
    tx = identity.store.get_transaction(state)
    mock.nonce = tx["nonce"]
    first = identity.oidc.callback(code="c1", state=state)
    assert first["session"]["token"]
    with pytest.raises(BillingError) as replay:
        identity.oidc.callback(code="c1", state=state)
    assert replay.value.code == "invalid_state"
    # expired state
    start2 = identity.oidc.start_login(tenant["id"])
    with identity.store.tx() as connection:
        connection.execute(
            "UPDATE oidc_login_transactions SET expires_at = ? WHERE state = ?",
            ("2000-01-01T00:00:00+00:00", start2["state"]),
        )
    with pytest.raises(BillingError) as expired:
        identity.oidc.callback(code="c2", state=start2["state"])
    assert expired.value.code == "invalid_state"
    # provider error callback
    start3 = identity.oidc.start_login(tenant["id"])
    with pytest.raises(BillingError) as denied:
        identity.oidc.callback(code=None, state=start3["state"], error="access_denied")
    assert denied.value.code == "login_cancelled"
    # token endpoint error
    start4 = identity.oidc.start_login(tenant["id"])
    mock.nonce = identity.store.get_transaction(start4["state"])["nonce"]
    mock.token_status = 400
    with pytest.raises(BillingError) as token_err:
        identity.oidc.callback(code="c4", state=start4["state"])
    assert token_err.value.code == "token_exchange_failed"
    mock.token_status = 200
    # missing id_token
    start5 = identity.oidc.start_login(tenant["id"])
    mock.nonce = identity.store.get_transaction(start5["state"])["nonce"]
    mock.token_include_id_token = False
    with pytest.raises(BillingError) as missing_id:
        identity.oidc.callback(code="c5", state=start5["state"])
    assert missing_id.value.code == "invalid_token"
    mock.token_include_id_token = True


def test_bind_only_reject_and_manual_bind_unbind(identity_env) -> None:
    identity, billing, tenant = _tenant(identity_env)
    mock = identity_env[3]
    identity.oidc.update_config(tenant["id"], _config(tenant["id"], provisioning_mode="reject"))
    with pytest.raises(BillingError) as denied:
        _login(identity, mock, tenant["id"])
    assert denied.value.code == "identity_not_bound"
    identity.oidc.update_config(tenant["id"], _config(tenant["id"], provisioning_mode="bind_only"))
    with pytest.raises(BillingError):
        _login(identity, mock, tenant["id"])
    member = billing.auth.create_member(
        billing.auth.local_principal(), username="bob", password="secret1", role="viewer",
        tenant_id=tenant["id"],
    )
    # bind manually then login resolves
    bound = identity.resolver.bind(tenant["id"], member_id=member["id"], subject="other-sub", email="b@x.test")
    assert bound["subject"] == "other-sub"
    with pytest.raises(BillingError) as conflict:
        identity.resolver.bind(tenant["id"], member_id=member["id"], subject="other-sub")
    assert conflict.value.status_code == 409
    identities = identity.resolver.list_identities(tenant["id"])
    assert identities and "***" in identities[0]["email"]
    unbound = identity.resolver.unbind(tenant["id"], bound["id"])
    assert unbound["status"] == "unbound"
    assert any(item["action"] == "oidc.unbind" for item in identity.store.query_audit(tenant["id"]))


def test_login_policy_local_emergency_and_session_recheck(identity_env) -> None:
    identity, billing, tenant = _tenant(identity_env)
    mock = identity_env[3]
    identity.oidc.update_config(tenant["id"], _config(tenant["id"]))
    # create a local member and SSO member
    billing.auth.create_member(
        billing.auth.local_principal(), username="local-user", password="secret1", role="member",
        tenant_id=tenant["id"],
    )
    with pytest.raises(BillingError) as recheck_err:
        identity.oidc.update_login_policy(tenant["id"], {"session_recheck_seconds": 0})
    assert recheck_err.value.status_code == 400
    identity.oidc.update_login_policy(tenant["id"], {
        "allow_local_password": False, "allow_local_admin_fallback": True,
        "enforce_sso": True, "session_recheck_seconds": 30, "recheck_strict": True,
    })
    # ordinary member local login denied
    with pytest.raises(BillingError) as sso_required:
        billing.auth.login("local-user", "secret1")
    assert sso_required.value.code == "sso_required"
    # default tenant owner login allowed only as local emergency request when platform fallback enabled
    default_tenant_id = billing.default_tenant_id()
    billing.auth.create_member(
        billing.auth.local_principal(), username="default-owner", password="secret1", role="owner",
    )
    identity.oidc.update_login_policy(default_tenant_id, {
        "allow_local_password": False, "allow_local_admin_fallback": True,
        "enforce_sso": True, "session_recheck_seconds": 30,
    })
    owner = billing.auth.login("default-owner", "secret1", local_request=True)
    assert owner["token"]
    with pytest.raises(BillingError):
        billing.auth.login("default-owner", "secret1", local_request=False)
    identity.update_config({"local_admin_fallback_enabled": False})
    with pytest.raises(BillingError):
        billing.auth.login("default-owner", "secret1", local_request=True)
    # SSO session recheck: periodic vs force; IdP disables member
    identity.update_config({"local_admin_fallback_enabled": True})
    session = _login(identity, mock, tenant["id"], claims={"preferred_username": "carol"})["session"]
    token = session["token"]
    assert billing.auth.authenticate_token(token)["member"]["username"] == "carol"
    mock.userinfo_status = 403
    # within interval (no force) recheck skipped -> still valid
    assert billing.auth.authenticate_token(token)["member"]["username"] == "carol"
    # forced recheck detects disable
    with pytest.raises(BillingError) as revoked:
        billing.auth.authenticate_token(token, force_recheck=True)
    assert revoked.value.code == "session_revoked"
    # IdP unreachable non-strict grace vs strict rejection
    session2 = _login(identity, mock, tenant["id"], claims={"preferred_username": "dave", "sub": "user-2"})["session"]
    mock.userinfo_status = 500
    identity.oidc.update_login_policy(tenant["id"], {"recheck_strict": False})
    assert billing.auth.authenticate_token(session2["token"], force_recheck=True)["member"]["username"] == "dave"
    identity.oidc.update_login_policy(tenant["id"], {"recheck_strict": True})
    with pytest.raises(BillingError):
        billing.auth.authenticate_token(session2["token"], force_recheck=True)
