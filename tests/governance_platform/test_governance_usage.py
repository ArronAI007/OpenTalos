"""Plan usage, period windows, legacy and rate snapshots (019 US2)."""

from __future__ import annotations

import datetime

import pytest
from governance_platform.errors import GovernanceError


def _plan(code="pro", **overrides):
    data = {
        "code": code, "name": code.title(), "allowed_models": ["openai/*"],
        "monthly_requests": 100, "monthly_tokens": 10000,
        "monthly_cost_micros": 1_000_000, "rpm": 60, "tpm": 2000,
        "max_concurrency": 5, "overage_mode": "block",
    }
    data.update(overrides)
    return data


def test_usage_quotas_overage_and_legacy(governance_env) -> None:
    governance, billing, _access, _db = governance_env
    tenant = billing.store.default_tenant()
    # legacy tenant with no plan
    legacy = governance.usage(tenant["id"])
    assert legacy["plan"] is None and legacy["legacy"] is True and legacy["allowed_models"] == []
    assert all(q["limit"] is None and q["remaining"] is None for q in legacy["quotas"].values())
    plan = governance.create_plan(_plan(overage_mode="wallet"))
    governance.assign_plan(tenant["id"], plan["id"])
    period = "2026-01"
    with governance.store.tx() as connection:
        connection.execute(
            "INSERT INTO governance_period_usage (tenant_id, period_id, requests, tokens, cost_micros, updated_at)"
            " VALUES (?, ?, 120, 5000, 1500000, ?)",
            (tenant["id"], period, "2026-01-15T00:00:00+00:00"),
        )
        connection.execute(
            "INSERT INTO governance_leases (id, request_id, tenant_id, key_id, model_requested, period_id,"
            " status, admitted_at, settled_at, expires_at, tokens, cost_micros)"
            " VALUES ('l1', 'r1', ?, NULL, 'openai/gpt-4o', ?, 'settled', ?, ?, ?, 500, 1000)",
            (tenant["id"], period, datetime.datetime.now(datetime.UTC).isoformat(),
             datetime.datetime.now(datetime.UTC).isoformat(), datetime.datetime.now(datetime.UTC).isoformat()),
        )
    usage = governance.usage(tenant["id"], period_id=period)
    assert usage["legacy"] is False and usage["plan"]["code"] == "pro"
    assert usage["period_id"] == period
    assert usage["period_start"] == "2026-01-01T00:00:00+00:00"
    assert usage["period_end"] == "2026-02-01T00:00:00+00:00"
    assert usage["reset_at"] == usage["period_end"]
    requests = usage["quotas"]["requests"]
    assert requests["limit"] == 100 and requests["used"] == 120
    assert requests["remaining"] == 0 and requests["overage"] == 20 and requests["percent"] == 120.0
    tokens = usage["quotas"]["tokens"]
    assert tokens["used"] == 5000 and tokens["remaining"] == 5000 and tokens["percent"] == 50.0
    cost = usage["quotas"]["cost_micros"]
    assert cost["used"] == 1_500_000 and cost["overage"] == 500_000
    # historical empty period returns zeros; future/illegal rejected
    empty = governance.usage(tenant["id"], period_id="2025-12")
    assert empty["quotas"]["requests"]["used"] == 0
    with pytest.raises(GovernanceError) as bad:
        governance.usage(tenant["id"], period_id="2026-13")
    assert bad.value.code == "invalid_period" and bad.value.status_code == 400
    with pytest.raises(GovernanceError) as future:
        governance.usage(tenant["id"], period_id="2999-01")
    assert future.value.code == "invalid_period"
    # rate limits snapshot includes current windows and plan limits
    assert usage["rate_limits"]["rpm"]["limit"] == 60
    assert usage["rate_limits"]["max_concurrency"]["limit"] == 5
    assert usage["allowed_models"] == ["openai/*"]


def test_zero_quota_percent_and_downgrade_keeps_usage(governance_env) -> None:
    governance, billing, _access, _db = governance_env
    tenant = billing.store.default_tenant()
    free = governance.create_plan(_plan(code="free", monthly_requests=0))
    pro = governance.create_plan(_plan(code="pro", monthly_requests=100))
    governance.assign_plan(tenant["id"], pro["id"])
    period = "2026-03"
    with governance.store.tx() as connection:
        connection.execute(
            "INSERT INTO governance_period_usage (tenant_id, period_id, requests, tokens, cost_micros, updated_at)"
            " VALUES (?, ?, 40, 0, 0, ?)",
            (tenant["id"], period, "2026-03-01T00:00:00+00:00"),
        )
    governance.assign_plan(tenant["id"], free["id"])
    usage = governance.usage(tenant["id"], period_id=period)
    assert usage["plan"]["code"] == "free"
    assert usage["quotas"]["requests"]["used"] == 40
    assert usage["quotas"]["requests"]["limit"] == 0
    assert usage["quotas"]["requests"]["overage"] == 40
    assert usage["quotas"]["requests"]["percent"] == 100
