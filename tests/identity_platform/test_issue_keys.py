"""Short-lived key issuance constraints (018 US3 T030/T034)."""

from __future__ import annotations

import datetime

import pytest
from billing_platform.auth import BillingError


def _issuer(identity, tenant_id, **overrides):
    data = {
        "name": "issuer-1", "max_ttl_seconds": 3600,
        "allowed_models": ["openai/gpt-4o", "openai/gpt-4o-mini"],
        "allowed_scopes": ["chat.read"],
        "limits": {"daily_requests": 100, "token_limit": 1000},
        "cascade_derived": True,
    }
    data.update(overrides)
    return identity.issuers.create_issuer(tenant_id, data)


def test_short_key_constraints_and_plaintext_once(identity_env) -> None:
    identity, billing, access, _mock, _db = identity_env
    tenant = billing.store.default_tenant()
    issuer = _issuer(identity, tenant["id"])
    ok = identity.issuers.create_short_key(
        tenant["id"],
        {"ttl_seconds": 600, "allowed_models": ["openai/gpt-4o"], "scopes": ["chat.read"],
         "limits": {"daily_requests": 10, "token_limit": 500}},
        issuer_id=issuer["id"],
    )
    assert ok["key"] and ok["source"] == "issuer"
    assert ok["expires_at"]
    assert ok["allowed_models"] == ["openai/gpt-4o"]
    # empty allowed_models inherits issuer range (no escalation)
    inherited = identity.issuers.create_short_key(
        tenant["id"], {"ttl_seconds": 600, "limits": {"daily_requests": 5, "token_limit": 100}},
        issuer_id=issuer["id"],
    )
    assert set(inherited["allowed_models"]) == {"openai/gpt-4o", "openai/gpt-4o-mini"}
    principal = access.authenticate(f"Bearer {ok['key']}")
    assert principal["tenant_id"] == tenant["id"] and principal["source"] == "issuer"
    # expiry default 900/15m when omitted
    default_ttl = identity.issuers.create_short_key(
        tenant["id"], {"limits": {"daily_requests": 1, "token_limit": 10}}, issuer_id=issuer["id"]
    )
    expires = datetime.datetime.fromisoformat(default_ttl["expires_at"])
    delta = (expires - datetime.datetime.now(datetime.UTC)).total_seconds()
    assert 800 <= delta <= 900
    # validations
    cases = [
        ({"ttl_seconds": 7200, "limits": {"daily_requests": 1, "token_limit": 10}}, "ttl_exceeds_limit"),
        ({"ttl_seconds": 600, "allowed_models": ["openai/other"], "limits": {"daily_requests": 1, "token_limit": 10}}, "scope_not_allowed"),
        ({"ttl_seconds": 600, "scopes": ["models.read"], "limits": {"daily_requests": 1, "token_limit": 10}}, "scope_not_allowed"),
        ({"ttl_seconds": 600, "scopes": ["admin.keys"], "limits": {"daily_requests": 1, "token_limit": 10}}, "admin_scope_denied"),
        ({"ttl_seconds": 600, "limits": {"daily_requests": 101, "token_limit": 10}}, "limit_exceeds_issuer"),
        ({"ttl_seconds": 600, "limits": {"daily_requests": 1}}, "limit_exceeds_issuer"),
        ({"ttl_seconds": 600}, "limit_exceeds_issuer"),
    ]
    for payload, code in cases:
        with pytest.raises(BillingError) as error:
            identity.issuers.create_short_key(tenant["id"], payload, issuer_id=issuer["id"])
        assert error.value.code == code, (payload, error.value.code)
    # platform max TTL for owner-created keys
    with pytest.raises(BillingError) as too_long:
        identity.issuers.create_short_key(tenant["id"], {"ttl_seconds": 200000})
    assert too_long.value.code == "ttl_exceeds_limit"
    # plaintext never in list or audit
    listed = identity.issuers.list_keys(tenant["id"])
    assert all("key" not in key for key in listed)
    audits = identity.store.query_audit(tenant["id"])
    assert ok["key"] not in str(audits)
