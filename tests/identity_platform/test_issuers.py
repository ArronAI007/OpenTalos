"""Issuer key management and constraints (018 US3)."""

from __future__ import annotations

import pytest
from billing_platform.auth import BillingError
from gateway_access.store import GatewayAccessDeniedError


def _issuer(identity, tenant_id, **overrides):
    data = {
        "name": "ci-issuer", "max_ttl_seconds": 3600,
        "allowed_models": ["openai/gpt-4o"], "allowed_scopes": ["chat.read"],
        "limits": {"daily_requests": 100, "cost_limit_micros": 5000000},
        "cascade_derived": True,
    }
    data.update(overrides)
    return identity.issuers.create_issuer(tenant_id, data)


def test_issuer_creation_validation_and_cannot_infer(identity_env) -> None:
    identity, billing, access, _mock, _db = identity_env
    tenant = billing.store.default_tenant()
    created = _issuer(identity, tenant["id"])
    assert created["key"].startswith("ok_issuer_")
    assert "key_hash" not in created
    listed = identity.issuers.list_issuers(tenant["id"])
    assert listed and "key" not in listed[0] and "key_hash" not in listed[0]
    with pytest.raises(BillingError) as dup:
        _issuer(identity, tenant["id"])
    assert dup.value.status_code == 409
    with pytest.raises(BillingError):
        _issuer(identity, tenant["id"], name="bad-admin", allowed_scopes=["chat.read", "admin.keys"])
    with pytest.raises(BillingError):
        _issuer(identity, tenant["id"], name="bad-ttl", max_ttl_seconds=90000)
    with pytest.raises(BillingError):
        _issuer(identity, tenant["id"], name="bad-limit", limits={"daily_requests": -1})
    principal = access.authenticate(f"Bearer {created['key']}")
    assert principal["kind"] == "issuer"
    with pytest.raises(GatewayAccessDeniedError):
        access.require(principal, scope="chat.read")
    audits = identity.store.query_audit(tenant["id"])
    assert any(item["action"] == "issuer.created" for item in audits)
    assert created["key"] not in str(audits)


def test_update_and_revoke_issuer(identity_env) -> None:
    identity, billing, _access, _mock, _db = identity_env
    tenant = billing.store.default_tenant()
    issuer = _issuer(identity, tenant["id"])
    updated = identity.issuers.update_issuer(
        tenant["id"], issuer["id"], {"max_ttl_seconds": 1800, "cascade_derived": False}
    )
    assert updated["max_ttl_seconds"] == 1800 and updated["cascade_derived"] is False
    revoked = identity.issuers.revoke_issuer(tenant["id"], issuer["id"])
    assert revoked["ok"] is True
    assert identity.issuers.get_issuer(tenant["id"], issuer["id"])["status"] == "revoked"
    with pytest.raises(BillingError) as revoked_use:
        identity.issuers.create_short_key(
            tenant["id"], {"ttl_seconds": 600}, issuer_id=issuer["id"]
        )
    assert revoked_use.value.status_code == 401
