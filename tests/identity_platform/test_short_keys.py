"""GatewayAccessStore short-lived key expiry, kind and active count (018 T010)."""

from __future__ import annotations

import datetime

import pytest
from gateway_access.store import GatewayAccessDeniedError, GatewayAccessExpiredError


def test_expired_short_key_rejected_active_count_excludes(identity_env) -> None:
    identity, billing, access, _mock, _db = identity_env
    tenant = billing.store.default_tenant()
    issuer = identity.issuers.create_issuer(tenant["id"], {
        "name": "expiry-issuer", "max_ttl_seconds": 3600,
        "allowed_models": ["m"], "allowed_scopes": ["chat.read"],
    })
    key = identity.issuers.create_short_key(tenant["id"], {"name": "short", "ttl_seconds": 600}, issuer_id=issuer["id"])
    assert access.active_key_count() == 1
    assert access.get_key(key["id"])["state"] == "active"
    past = (datetime.datetime.now(datetime.UTC) - datetime.timedelta(seconds=1)).isoformat()
    with access._connect() as connection:
        connection.execute("UPDATE gateway_keys SET expires_at = ? WHERE id = ?", (past, key["id"]))
    assert access.active_key_count() == 0
    with pytest.raises(GatewayAccessDeniedError) as error:
        access.authenticate(f"Bearer {key['key']}")
    assert error.value.status_code == 401
    # issuer key authenticates as kind issuer and cannot be used for inference
    issuer_principal = access.authenticate(f"Bearer {issuer['key']}")
    assert issuer_principal["kind"] == "issuer"
    with pytest.raises(GatewayAccessDeniedError):
        access.require(issuer_principal, scope="chat.read")
    assert access.get_key(key["id"])["state"] == "expired"
    assert access.get_key(key["id"])["expired_at"] is None  # expiry is computed until cleanup
    listed = access.list_keys()
    assert listed[0]["id"] == key["id"] and listed[0]["state"] == "expired"


def test_reserve_rejects_expired_key(identity_env) -> None:
    identity, billing, access, _mock, _db = identity_env
    tenant = billing.store.default_tenant()
    issuer = identity.issuers.create_issuer(tenant["id"], {
        "name": "reserve-issuer", "max_ttl_seconds": 3600,
        "allowed_models": ["m"], "allowed_scopes": ["chat.read"],
    })
    key = identity.issuers.create_short_key(tenant["id"], {
        "name": "reserve-key", "ttl_seconds": 600, "limits": {"daily_requests": 5},
    }, issuer_id=issuer["id"])
    principal = access.authenticate(f"Bearer {key['key']}")
    past = (datetime.datetime.now(datetime.UTC) - datetime.timedelta(seconds=5)).isoformat()
    with access._connect() as connection:
        connection.execute("UPDATE gateway_keys SET expires_at = ? WHERE id = ?", (past, key["id"]))
    with pytest.raises(GatewayAccessDeniedError):
        access.reserve(principal, model="m")
    assert GatewayAccessExpiredError is not None
