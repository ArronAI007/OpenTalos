"""Passwords, sessions, rate limit and last-owner protection (017 US1 T010/T014)."""

from __future__ import annotations

import datetime
from pathlib import Path

import pytest

from billing_platform.auth import BillingError, hash_password, verify_password
from billing_platform.store import BillingStore


def test_password_hashing_and_validation(store: BillingStore) -> None:
    encoded = hash_password("secret1")
    assert encoded.startswith("scrypt$") and "secret1" not in encoded
    assert verify_password("secret1", encoded) is True
    assert verify_password("wrong", encoded) is False
    assert verify_password("secret1", "garbage") is False
    with pytest.raises(BillingError):
        hash_password("123")


def test_login_session_expiry_revoke_and_rate_limit(service, store: BillingStore) -> None:
    service.auth.create_tenant(name="Acme", owner_username="alice", owner_password="secret1")
    with pytest.raises(BillingError) as bad:
        service.auth.login("alice", "nope")
    assert bad.value.status_code == 401
    result = service.auth.login("alice", "secret1")
    token = result["token"]
    assert verify_password("secret1", store._connect().execute(
        "SELECT password_hash FROM tenant_members WHERE username = 'alice'"
    ).fetchone()[0])
    principal = service.auth.authenticate_token(token)
    assert principal["role"] == "owner" and principal["tenant"]["name"] == "Acme"
    # session TTL config reflected
    service.auth.logout(token)
    with pytest.raises(BillingError):
        service.auth.authenticate_token(token)
    token2 = service.auth.login("alice", "secret1")["token"]
    with store.tx() as connection:
        past = (datetime.datetime.now(datetime.timezone.utc) - datetime.timedelta(seconds=1)).isoformat()
        connection.execute("UPDATE member_sessions SET expires_at = ? WHERE member_id = ?", (past, principal["member_id"]))
    with pytest.raises(BillingError) as expired:
        service.auth.authenticate_token(token2)
    assert expired.value.status_code == 401
    # rate limit after repeated failures
    for _ in range(10):
        with pytest.raises(BillingError):
            service.auth.login("alice", "wrong-pass")
    with pytest.raises(BillingError) as limited:
        service.auth.login("alice", "secret1")
    assert limited.value.status_code == 429


def test_member_disable_downgrade_and_last_owner(service, store: BillingStore) -> None:
    tenant = service.auth.create_tenant(name="Acme", owner_username="alice", owner_password="secret1")
    alice_token = service.auth.login("alice", "secret1")["token"]
    alice = service.auth.authenticate_token(alice_token)
    member = service.auth.create_member(
        alice, username="bob", display_name="Bob", password="secret2", role="admin"
    )
    bob_token = service.auth.login("bob", "secret2")["token"]
    assert service.auth.authenticate_token(bob_token)["role"] == "admin"
    # downgrade takes effect immediately
    service.auth.update_member(alice, member["id"], role="viewer")
    assert service.auth.authenticate_token(bob_token)["role"] == "viewer"
    # disable revokes sessions
    service.auth.update_member(alice, member["id"], status="disabled")
    with pytest.raises(BillingError):
        service.auth.authenticate_token(bob_token)
    with pytest.raises(BillingError) as invalid:
        service.auth.login("bob", "secret2")
    assert invalid.value.status_code == 401
    # last active owner cannot be disabled/demoted
    with pytest.raises(BillingError) as last_owner:
        service.auth.update_member(alice, alice["member_id"], role="admin")
    assert last_owner.value.status_code == 400
    with pytest.raises(BillingError):
        service.auth.update_member(alice, alice["member_id"], status="disabled")
    # audit log never contains password hashes or plaintext
    audits = service.auth.list_audit(tenant["id"])
    text = str(audits)
    assert "scrypt$" not in text and "secret1" not in text and "secret2" not in text


def test_purge_expired_sessions(service, store: BillingStore) -> None:
    service.auth.create_tenant(name="PurgeCo", owner_username="purge-owner", owner_password="secret1")
    token = service.auth.login("purge-owner", "secret1")["token"]
    with store.tx() as connection:
        connection.execute(
            "UPDATE member_sessions SET expires_at = '2000-01-01T00:00:00+00:00'"
        )
    purged = service.auth.purge_expired_sessions()
    assert purged >= 1
    with pytest.raises(BillingError):
        service.auth.authenticate_token(token)
