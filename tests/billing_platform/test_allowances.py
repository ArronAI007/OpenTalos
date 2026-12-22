"""Free allowance grants, ordering, expiry and auto rules (017 US3 T029/T032)."""

from __future__ import annotations

import datetime
import sqlite3

import pytest

from billing_platform.auth import BillingError


def _consume(service, tenant_id, model, gross, tokens=0):
    with service.store.tx() as connection:
        return service.allowances.consume(connection, tenant_id, model, gross, tokens, {})


def test_grant_consumption_order_expiry_and_revoke(service) -> None:
    tenant_id = service.store.default_tenant()["id"]
    soon = (datetime.datetime.now(datetime.timezone.utc) + datetime.timedelta(days=1)).replace(microsecond=0).isoformat()
    later = (datetime.datetime.now(datetime.timezone.utc) + datetime.timedelta(days=30)).replace(microsecond=0).isoformat()
    late_grant = service.allowances.grant(tenant_id, kind="amount", total_micros=5_000, expires_at=later)
    early_grant = service.allowances.grant(tenant_id, kind="amount", total_micros=5_000, expires_at=soon)
    with service.store.tx() as connection:
        free, _ = service.allowances.consume(connection, tenant_id, "m1", 6_000, 0, {})
    assert free == 6_000
    rows = {row["id"]: row for row in service.allowances.list_allowances(tenant_id)}
    assert rows[early_grant["id"]]["used_micros"] == 5_000
    assert rows[early_grant["id"]]["status"] == "exhausted"
    assert rows[late_grant["id"]]["used_micros"] == 1_000
    # scope mismatch ignored
    scoped = service.allowances.grant(tenant_id, kind="amount", total_micros=5_000, scope_model="other")
    free2, _ = _consume(service, tenant_id, "m1", 1_000)
    assert free2 == 1_000  # consumed from late_grant remaining, not scoped
    # expired allowances become unavailable and cannot be consumed
    past = (datetime.datetime.now(datetime.timezone.utc) - datetime.timedelta(seconds=5)).replace(microsecond=0).isoformat()
    expired = service.allowances.grant(tenant_id, kind="amount", total_micros=10_000, expires_at=past)
    free3, _ = _consume(service, tenant_id, "m1", 10_000)
    assert free3 == 3_000  # remaining balance of the later grant; expired grant is skipped
    statuses = {row["id"]: row["status"] for row in service.allowances.list_allowances(tenant_id)}
    assert statuses[expired["id"]] == "expired"
    revoked = service.allowances.revoke(tenant_id, scoped["id"])
    assert revoked["status"] == "revoked"


def test_tokens_allowance_and_auto_grant_rules_idempotent(service) -> None:
    tenant_id = service.store.default_tenant()["id"]
    grant = service.allowances.grant(tenant_id, kind="tokens", total_tokens=100)
    with service.store.tx() as connection:
        free, used_tokens = service.allowances.consume(connection, tenant_id, "m1", 1_000, 40, {})
    assert used_tokens == 40 and free == 1_000
    rules = service.allowances.set_grant_rules(
        [{"rule_id": "monthly-credit", "kind": "amount", "amount_micros": 50_000, "period_type": "monthly"}]
    )
    assert rules[0]["amount_micros"] == 50_000
    first = service.allowances.auto_grant(tenant_id, period_id="2026-12", period_end="2027-01-01T00:00:00+00:00")
    second = service.allowances.auto_grant(tenant_id, period_id="2026-12", period_end="2027-01-01T00:00:00+00:00")
    assert first == 1 and second == 0
    with pytest.raises(BillingError):
        service.allowances.grant(tenant_id, kind="amount", total_micros=0)
    with pytest.raises(BillingError):
        service.allowances.grant(tenant_id, kind="bogus", total_micros=100)
    with pytest.raises(BillingError):
        service.allowances.set_grant_rules([{"kind": "amount", "amount_micros": 0}])


def test_token_allowance_expiry_and_exhaustion(service) -> None:
    tenant_id = service.store.default_tenant()["id"]
    past = (datetime.datetime.now(datetime.timezone.utc) - datetime.timedelta(seconds=5)).replace(microsecond=0).isoformat()
    expired = service.allowances.grant(tenant_id, kind="tokens", total_tokens=50, expires_at=past)
    with service.store.tx() as connection:
        free, used = service.allowances.consume(connection, tenant_id, "m1", 1_000, 40, {})
    assert free == 0 and used == 0
    rows = {row["id"]: row for row in service.allowances.list_allowances(tenant_id)}
    assert rows[expired["id"]]["status"] == "expired"
    active = service.allowances.grant(tenant_id, kind="tokens", total_tokens=30)
    with service.store.tx() as connection:
        free2, used2 = service.allowances.consume(connection, tenant_id, "m1", 1_000, 100, {})
    assert used2 == 30 and free2 == 300
    rows = {row["id"]: row for row in service.allowances.list_allowances(tenant_id)}
    assert rows[active["id"]]["status"] == "exhausted"
