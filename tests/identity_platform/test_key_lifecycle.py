"""Short-lived key rotation/revocation/cascade/expiry (018 US3 T031/T035)."""

from __future__ import annotations

import datetime

import pytest
from billing_platform.auth import BillingError
from gateway_access.store import GatewayAccessDeniedError
from identity_platform.store import now_iso


def _issuer(identity, tenant_id, **overrides):
    data = {
        "name": "lifecycle-issuer", "max_ttl_seconds": 3600,
        "allowed_scopes": ["chat.read"], "allowed_models": ["openai/gpt-4o"],
        "limits": {"daily_requests": 100}, "cascade_derived": True,
    }
    data.update(overrides)
    return identity.issuers.create_issuer(tenant_id, data)


def _key(identity, tenant_id, issuer_id, **overrides):
    data = {"ttl_seconds": 600, "limits": {"daily_requests": 10}}
    data.update(overrides)
    return identity.issuers.create_short_key(tenant_id, data, issuer_id=issuer_id)


def test_rotate_immediate_and_grace(identity_env) -> None:
    identity, billing, access, _mock, _db = identity_env
    tenant = billing.store.default_tenant()
    issuer = _issuer(identity, tenant["id"])
    first = _key(identity, tenant["id"], issuer["id"])
    rotated = identity.issuers.rotate_key(tenant["id"], first["id"])
    assert rotated["key"] and rotated["id"] != first["id"]
    with pytest.raises(GatewayAccessDeniedError):
        access.authenticate(f"Bearer {first['key']}")
    assert access.authenticate(f"Bearer {rotated['key']}")["id"] == rotated["id"]
    old_row = access.get_key(first["id"])
    assert old_row["status"] == "revoked"
    new_row = access.get_key(rotated["id"])
    assert new_row["rotated_from_key_id"] == first["id"]
    # grace rotation keeps old key usable until grace expiry
    second = _key(identity, tenant["id"], issuer["id"])
    third = identity.issuers.rotate_key(tenant["id"], second["id"], grace_seconds=120)
    old_after = access.get_key(second["id"])
    assert old_after["status"] == "active"
    assert "expires_at" in old_after and old_after["expires_at"] > now_iso()
    assert access.authenticate(f"Bearer {second['key']}")["id"] == second["id"]
    assert access.authenticate(f"Bearer {third['key']}")["id"] == third["id"]
    audits = identity.store.query_audit(tenant["id"])
    assert sum(1 for a in audits if a["action"] == "key.rotated") == 2


def test_issuer_revoke_cascade_default_and_disable(identity_env) -> None:
    identity, billing, access, _mock, _db = identity_env
    tenant = billing.store.default_tenant()
    issuer = _issuer(identity, tenant["id"])
    k1 = _key(identity, tenant["id"], issuer["id"])
    k2 = _key(identity, tenant["id"], issuer["id"])
    result = identity.issuers.revoke_issuer(tenant["id"], issuer["id"])
    assert result["revoked_keys"] == 2
    for key in (k1, k2):
        assert access.get_key(key["id"])["status"] == "revoked"
        with pytest.raises(GatewayAccessDeniedError):
            access.authenticate(f"Bearer {key['key']}")
    audits = identity.store.query_audit(tenant["id"])
    assert any(a["action"] == "issuer.revoked" for a in audits)
    assert sum(1 for a in audits if a["action"] == "key.revoked") >= 2
    # non-cascade issuer leaves derived keys active but blocks new issuance
    issuer2 = _issuer(identity, tenant["id"], name="no-cascade", cascade_derived=False)
    k3 = _key(identity, tenant["id"], issuer2["id"])
    result2 = identity.issuers.revoke_issuer(tenant["id"], issuer2["id"])
    assert result2["revoked_keys"] == 0
    assert access.authenticate(f"Bearer {k3['key']}")["id"] == k3["id"]
    with pytest.raises(BillingError):
        _key(identity, tenant["id"], issuer2["id"])


def test_revoke_bulk_and_member_removal_and_tenant_suspend(identity_env) -> None:
    identity, billing, access, _mock, _db = identity_env
    tenant = billing.store.default_tenant()
    issuer = _issuer(identity, tenant["id"])
    k1 = _key(identity, tenant["id"], issuer["id"])
    k2 = _key(identity, tenant["id"], issuer["id"])
    assert identity.issuers.revoke_key(tenant["id"], k1["id"])["ok"] is True
    assert identity.issuers.revoke_key(tenant["id"], k1["id"])["duplicate"] is True
    assert access.get_key(k1["id"])["status"] == "revoked"
    bulk = identity.issuers.bulk_revoke(tenant["id"], issuer_id=issuer["id"])
    assert bulk["revoked"] == 1 and bulk["ids"] == [k2["id"]]
    assert any(a["action"] == "key.bulk_revoked" for a in identity.store.query_audit(tenant["id"]))
    # member removal revokes their created keys
    member = billing.auth.create_member(
        billing.auth.local_principal(), username="keyowner", password="secret1", role="member"
    )
    owned = identity.issuers.create_short_key(
        tenant["id"], {"ttl_seconds": 600}, actor_member_id=member["id"]
    )
    assert access.get_key(owned["id"])["status"] == "active"
    billing.auth.delete_member(billing.auth.local_principal(), member["id"])
    assert access.get_key(owned["id"])["status"] == "revoked"
    # tenant suspension blocks authentication and bulk revokes short keys
    other = billing.auth.create_tenant(name="SuspendCo")
    other_member = billing.auth.create_member(
        billing.auth.local_principal(), username="susp-owner", password="secret1", role="owner",
        tenant_id=other["id"],
    )
    susp_key = identity.issuers.create_short_key(
        other["id"], {"ttl_seconds": 600}, actor_member_id=other_member["id"]
    )
    billing.auth.update_tenant(
        billing.auth.local_principal(), other["id"], status="suspended"
    )
    with pytest.raises(GatewayAccessDeniedError):
        access.authenticate(f"Bearer {susp_key['key']}")
    count = identity.issuers.revoke_tenant_short_keys(other["id"])
    assert count == 1
    assert access.get_key(susp_key["id"])["status"] == "revoked"


def test_expiry_cleanup_reminders_and_health(identity_env) -> None:
    identity, billing, access, _mock, _db = identity_env
    tenant = billing.store.default_tenant()
    issuer = _issuer(identity, tenant["id"])
    expired_key = _key(identity, tenant["id"], issuer["id"])
    expiring_key = _key(identity, tenant["id"], issuer["id"])
    now = datetime.datetime.now(datetime.UTC).replace(microsecond=0)
    with access._connect() as connection:
        connection.execute(
            "UPDATE gateway_keys SET expires_at = ? WHERE id = ?",
            ((now - datetime.timedelta(seconds=10)).isoformat(), expired_key["id"]),
        )
        connection.execute(
            "UPDATE gateway_keys SET expires_at = ? WHERE id = ?",
            ((now + datetime.timedelta(seconds=600)).isoformat(), expiring_key["id"]),
        )
    notes: list[tuple[str, str]] = []
    result = identity.issuers.expire_and_notify(lambda t, b: notes.append((t, b)), now=now)
    assert result["expired"] == 1 and result["notified"] == 1
    with pytest.raises(GatewayAccessDeniedError):
        access.authenticate(f"Bearer {expired_key['key']}")
    assert access.get_key(expired_key["id"])["expired_at"] is not None
    assert notes, "expiring notification should be sent"
    # dedupe second run
    again = identity.issuers.expire_and_notify(lambda t, b: notes.append((t, b)), now=now)
    assert again["expired"] == 0 and again["notified"] == 0
    listed = identity.issuers.list_keys(tenant["id"], state="expired")
    assert [k["id"] for k in listed] == [expired_key["id"]]
    expiring = identity.issuers.expiring_keys(tenant["id"], within_seconds=3600)
    assert [k["id"] for k in expiring] == [expiring_key["id"]]
    # health summary + active count exclude expired
    summary = identity.health_summary()
    assert summary["issuer_keys_active"] == 1 and summary["short_keys_expiring"] == 1
    assert access.active_key_count() >= 1
