"""Gateway key rpm/tpm columns and stale reservation cleanup (019 T005)."""

from __future__ import annotations

import datetime

import pytest
from gateway_access.store import GatewayAccessStore


def test_key_rpm_tpm_validation_and_update(tmp_path) -> None:
    access = GatewayAccessStore(tmp_path / "keys.db")
    key = access.create_key(name="limited", scopes=["chat.read"], rpm=60, tpm=10000)
    assert key["rpm"] == 60 and key["tpm"] == 10000
    assert access.get_key(key["id"])["rpm"] == 60
    updated = access.update_key(key["id"], rpm=30, tpm=None)
    assert updated["rpm"] == 30 and updated["tpm"] is None
    for bad in (0, -1, True):
        with pytest.raises(ValueError):
            access.create_key(name=f"bad-{bad}", scopes=["chat.read"], rpm=bad)
    with pytest.raises(ValueError):
        access.update_key(key["id"], tpm=0)
    # default None preserves old behaviour
    plain = access.create_key(name="plain", scopes=["chat.read"])
    assert plain["rpm"] is None and plain["tpm"] is None


def test_cleanup_stale_reservations(tmp_path) -> None:
    access = GatewayAccessStore(tmp_path / "keys.db")
    key = access.create_key(name="concurrent", scopes=["chat.read"], concurrency_limit=1)
    principal = access.authenticate(f"Bearer {key['key']}")
    reservation = access.reserve(principal, model="m")
    old = (datetime.datetime.now(datetime.UTC) - datetime.timedelta(hours=2)).replace(microsecond=0).isoformat()
    with access._connect() as connection:
        connection.execute(
            "UPDATE gateway_active_reservations SET created_at = ? WHERE id = ?", (old, reservation["id"])
        )
    cutoff = (datetime.datetime.now(datetime.UTC) - datetime.timedelta(minutes=30)).replace(microsecond=0).isoformat()
    removed = access.cleanup_stale_reservations(cutoff)
    assert removed == 1
    # slot is available again
    assert access.reserve(principal, model="m")["id"]
