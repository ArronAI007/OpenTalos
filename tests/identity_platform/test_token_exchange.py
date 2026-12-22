"""OIDC token exchange, replay, idempotency and rate limiting (018 US2)."""

from __future__ import annotations

import time

import pytest
from billing_platform.auth import BillingError

REDIRECT = "http://127.0.0.1:8400/api/identity/oidc/callback"


def _setup(identity_env):
    identity, billing, access, mock, _db = identity_env
    tenant = billing.store.default_tenant()
    identity.oidc.update_config(tenant["id"], {
        "name": "Exchange IdP", "issuer": mock.issuer, "client_id": mock.client_id,
        "client_secret": "secret", "redirect_uri": REDIRECT, "enabled": True,
    })
    return identity, billing, access, mock, tenant


def _token(mock, *, sub="user-1", jti="jti-1", now=None, exp_offset=600, **claims):
    now = int(now if now is not None else time.time())
    payload = {
        "iss": mock.issuer, "aud": mock.client_id, "sub": sub, "jti": jti,
        "iat": now, "exp": now + exp_offset, "scope": "chat.read", **claims,
    }
    return mock.sign(payload)


def test_exchange_success_constraints_and_plaintext_once(identity_env) -> None:
    identity, _billing, access, mock, tenant = _setup(identity_env)
    token = _token(mock, jti="jti-ok")
    result = identity.exchange.exchange(token, {
        "ttl_seconds": 300, "name": "ci-job", "allowed_models": ["openai/gpt-4o"],
        "scopes": ["chat.read"], "limits": {"daily_requests": 20},
    })
    assert result["key"] and result["source"] == "oidc"
    assert result["expires_at"] and result["allowed_models"] == ["openai/gpt-4o"]
    principal = access.authenticate(f"Bearer {result['key']}")
    assert principal["tenant_id"] == tenant["id"] and principal["source"] == "oidc"
    key_row = access.get_key(result["id"])
    assert key_row["external_issuer"] == mock.issuer
    assert key_row["external_subject"] == "user-1"
    assert key_row["external_jti"] == "jti-ok"
    audits = identity.store.query_audit(tenant["id"])
    assert any(a["action"] == "token_exchange.issued" for a in audits)
    assert result["key"] not in str(audits)
    # tenant mismatch / claims model & scope / admin scope / ttl
    bad_cases = [
        ({"tenant_id": "other-tenant"}, "tenant_mismatch", 403),
        ({"allowed_models": ["openai/other"], "tenant_id": None}, "scope_not_allowed", 403),
        ({"scopes": ["models.read"]}, "scope_not_allowed", 403),
        ({"scopes": ["admin.keys"]}, "admin_scope_denied", 403),
        ({"ttl_seconds": 200000}, "ttl_exceeds_limit", 400),
    ]
    for index, (data, code, status) in enumerate(bad_cases):
        token_scope = ["chat.read", "admin.keys"] if code == "admin_scope_denied" else "chat.read"
        case_token = _token(
            mock, jti=f"jti-bad-{index}", allowed_models=["openai/gpt-4o"], scope=token_scope
        )
        payload = {"ttl_seconds": 300, **data}
        payload = {k: v for k, v in payload.items() if v is not None}
        with pytest.raises(BillingError) as error:
            identity.exchange.exchange(case_token, payload)
        assert error.value.code == code, (code, error.value.code)
        assert error.value.status_code == status
    # claims allowed_models restrict
    restricted = _token(mock, jti="jti-restrict", allowed_models=["m1"], scope=["chat.read"])
    with pytest.raises(BillingError) as not_allowed:
        identity.exchange.exchange(restricted, {"allowed_models": ["m2"]})
    assert not_allowed.value.code == "scope_not_allowed"


def test_exchange_invalid_tokens_and_missing_jti(identity_env) -> None:
    identity, _billing, _access, mock, _tenant = _setup(identity_env)
    # unknown issuer
    now = int(time.time())
    foreign = mock.sign({
        "iss": "https://unknown.test", "aud": mock.client_id, "sub": "u", "jti": "x",
        "iat": now, "exp": now + 300,
    })
    with pytest.raises(BillingError) as unknown:
        identity.exchange.exchange(foreign, {})
    assert unknown.value.status_code == 401
    # expired
    with pytest.raises(BillingError) as expired:
        identity.exchange.exchange(_token(mock, jti="jti-exp", exp_offset=-120), {})
    assert expired.value.code == "token_expired"
    # bad audience
    bad_aud = mock.sign({
        "iss": mock.issuer, "aud": "wrong-client", "sub": "u", "jti": "jti-aud",
        "iat": now, "exp": now + 300,
    })
    with pytest.raises(BillingError) as aud:
        identity.exchange.exchange(bad_aud, {})
    assert aud.value.status_code == 401
    # signature nonsense
    with pytest.raises(BillingError) as invalid:
        identity.exchange.exchange("not-a-jwt", {})
    assert invalid.value.status_code == 401
    # missing jti when required
    no_jti = mock.sign({
        "iss": mock.issuer, "aud": mock.client_id, "sub": "u", "iat": now, "exp": now + 300,
    })
    with pytest.raises(BillingError) as jti_required:
        identity.exchange.exchange(no_jti, {})
    assert jti_required.value.code == "jti_required"
    # require_jti=false falls back to token hash
    identity.update_config({"token_exchange_require_jti": False})
    ok = identity.exchange.exchange(no_jti, {})
    assert ok["key"]
