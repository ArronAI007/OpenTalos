"""Monthly quota accounting, block/wallet, lifecycle and denials (019 US3)."""

from __future__ import annotations

import datetime

import pytest
from governance_platform.errors import GovernanceError


def _setup(governance_env, **plan_overrides):
    governance, billing, access, _db = governance_env
    tenant = billing.store.default_tenant()
    data = {
        "code": "quota", "name": "Quota", "monthly_requests": 2,
        "monthly_tokens": 1000, "monthly_cost_micros": 1_000_000, "overage_mode": "block",
    }
    data.update(plan_overrides)
    plan = governance.create_plan(data)
    governance.assign_plan(tenant["id"], plan["id"])
    key = access.create_key(name="quota-key", scopes=["chat.read"], tenant_id=tenant["id"])
    principal = access.authenticate(f"Bearer {key['key']}")
    return governance, billing, access, tenant, principal


def _usage(governance, tenant_id, period_id=None):
    with governance.store._connect() as connection:
        row = connection.execute(
            "SELECT * FROM governance_period_usage WHERE tenant_id = ? AND period_id = ?",
            (tenant_id, period_id or datetime.datetime.now(datetime.UTC).strftime("%Y-%m")),
        ).fetchone()
    return dict(row) if row else {"requests": 0, "tokens": 0, "cost_micros": 0}


def test_block_quota_counts_requests_tokens_cost_and_denials(governance_env) -> None:
    governance, _billing, _access, tenant, principal = _setup(governance_env)
    result = governance.gate.admit(principal, "m", request_id="r1")
    lease = result["lease"]
    assert lease["status"] == "pending" and _usage(governance, tenant["id"])["requests"] == 0
    governance.gate.mark_started(lease["id"])
    assert _usage(governance, tenant["id"])["requests"] == 1
    settled = governance.gate.settle_lease("r1", input_tokens=600, output_tokens=0, cost_micros=300_000)
    assert settled["status"] == "settled" and settled["tokens"] == 600
    usage = governance.usage(tenant["id"])
    assert usage["quotas"]["tokens"]["used"] == 600
    assert usage["quotas"]["cost_micros"]["used"] == 300_000
    # second admitted request reaches monthly request limit
    second = governance.gate.admit(principal, "m", request_id="r2")
    governance.gate.mark_started(second["lease"]["id"])
    assert _usage(governance, tenant["id"])["requests"] == 2
    with pytest.raises(GovernanceError) as blocked:
        governance.gate.admit(principal, "m", request_id="r3")
    assert blocked.value.code == "plan_quota_exceeded" and blocked.value.status_code == 429
    assert blocked.value.limit_type == "monthly_requests"
    assert blocked.value.retry_after and blocked.value.retry_after >= 1
    assert blocked.value.headers["Retry-After"] == str(blocked.value.retry_after)
    assert blocked.value.headers["X-Quota-Metric"] == "requests"
    assert blocked.value.extra["reset_at"] == blocked.value.reset_at
    denials = governance.denials(tenant["id"], category="plan_quota_exceeded")
    assert denials["denials"] and denials["denials"][0]["request_id"] == "r3"
    assert denials["denials"][0]["limit_type"] == "monthly_requests"
    assert denials["summary"]["plan_quota_exceeded"] == 1
    # repeated settle/finish idempotent
    governance.gate.settle_lease("r1", input_tokens=600, output_tokens=0, cost_micros=300_000)
    governance.gate.finish(lease["id"])
    assert governance.usage(tenant["id"])["quotas"]["tokens"]["used"] == 600
    assert governance.usage(tenant["id"])["quotas"]["requests"]["used"] == 2


def test_token_and_cost_limits_use_gross_cost(governance_env) -> None:
    governance, _billing, _access, tenant, principal = _setup(
        governance_env, monthly_requests=None, monthly_tokens=100, monthly_cost_micros=500_000
    )
    result = governance.gate.admit(principal, "m", request_id="t1")
    governance.gate.mark_started(result["lease"]["id"])
    governance.gate.settle_lease("t1", input_tokens=60, output_tokens=50, cost_micros=600_000)
    with pytest.raises(GovernanceError) as blocked:
        governance.gate.admit(principal, "m", request_id="t2")
    # token limit checked before cost
    assert blocked.value.code == "plan_quota_exceeded" and blocked.value.limit_type == "monthly_tokens"
    # remove token limit to test cost metric
    plan = governance.store.current_plan(tenant["id"])[0]
    governance.update_plan(plan["id"], {"monthly_tokens": None})
    with pytest.raises(GovernanceError) as cost_blocked:
        governance.gate.admit(principal, "m", request_id="t3")
    assert cost_blocked.value.limit_type == "monthly_cost_micros"
    assert cost_blocked.value.headers["X-Quota-Metric"] == "cost_micros"


def test_pending_occupancy_release_failed_and_late_settle(governance_env) -> None:
    governance, _billing, _access, tenant, principal = _setup(governance_env, monthly_requests=1)
    first = governance.gate.admit(principal, "m", request_id="p1")
    with pytest.raises(GovernanceError) as pending_block:
        governance.gate.admit(principal, "m", request_id="p2")
    assert pending_block.value.code == "plan_quota_exceeded"
    # pending released (preflight failure) frees quota and does not count
    governance.gate.finish(first["lease"]["id"])
    assert _usage(governance, tenant["id"])["requests"] == 0
    second = governance.gate.admit(principal, "m", request_id="p3")
    governance.gate.mark_started(second["lease"]["id"])
    # upstream failure keeps request count, no token/cost
    governance.gate.finish(second["lease"]["id"])
    assert _usage(governance, tenant["id"]) == {
        "tenant_id": tenant["id"], "period_id": _usage(governance, tenant["id"])["period_id"],
        "requests": 1, "tokens": 0, "cost_micros": 0, "updated_at": _usage(governance, tenant["id"])["updated_at"],
    }
    # late settlement for a failed request adds tokens/cost once, does not double count request
    late = governance.gate.settle_lease("p3", input_tokens=10, output_tokens=5, cost_micros=100)
    assert late["status"] == "settled"
    usage = _usage(governance, tenant["id"])
    assert usage["requests"] == 1 and usage["tokens"] == 15 and usage["cost_micros"] == 100
    governance.gate.settle_lease("p3", input_tokens=10, output_tokens=5, cost_micros=100)
    assert _usage(governance, tenant["id"])["tokens"] == 15


def test_wallet_overage_and_limit_zero(governance_env) -> None:
    governance, _billing, _access, tenant, principal = _setup(
        governance_env, monthly_requests=1, monthly_tokens=10, overage_mode="wallet"
    )
    first = governance.gate.admit(principal, "m", request_id="w1")
    governance.gate.mark_started(first["lease"]["id"])
    governance.gate.settle_lease("w1", input_tokens=20, output_tokens=0, cost_micros=100)
    # wallet mode allows overage beyond request/token quota
    second = governance.gate.admit(principal, "m", request_id="w2")
    governance.gate.mark_started(second["lease"]["id"])
    governance.gate.settle_lease("w2", input_tokens=20, output_tokens=0, cost_micros=100)
    usage = governance.usage(tenant["id"])
    assert usage["quotas"]["requests"]["overage"] == 1
    assert usage["quotas"]["tokens"]["overage"] == 30
    # zero request quota blocks and records denial; alert state fires 100%
    zero = governance.create_plan({"code": "zero", "name": "Zero", "monthly_requests": 0})
    governance.assign_plan(tenant["id"], zero["id"])
    governance.update_plan(zero["id"], {"overage_mode": "block"})
    with pytest.raises(GovernanceError) as blocked:
        governance.gate.admit(principal, "m", request_id="w3")
    assert blocked.value.code == "plan_quota_exceeded" and blocked.value.limit_type == "monthly_requests"
    with governance.store._connect() as connection:
        alerts = connection.execute(
            "SELECT * FROM governance_alert_state WHERE tenant_id = ? AND metric = 'requests'",
            (tenant["id"],),
        ).fetchall()
    assert alerts and any(row["threshold_percent"] == 100 for row in alerts)


def test_period_reset_and_stale_cleanup(governance_env) -> None:
    governance, _billing, _access, tenant, principal = _setup(governance_env, monthly_requests=1)
    now = [datetime.datetime(2026, 1, 31, 23, 59, 0, tzinfo=datetime.UTC)]
    governance.store.clock = lambda: now[0]
    first = governance.gate.admit(principal, "m", request_id="jan")
    governance.gate.mark_started(first["lease"]["id"])
    with pytest.raises(GovernanceError):
        governance.gate.admit(principal, "m", request_id="jan2")
    jan_usage = governance.usage(tenant["id"])
    assert jan_usage["period_id"] == "2026-01" and jan_usage["quotas"]["requests"]["used"] == 1
    now[0] = datetime.datetime(2026, 2, 1, 0, 0, 1, tzinfo=datetime.UTC)
    feb = governance.gate.admit(principal, "m", request_id="feb")
    governance.gate.mark_started(feb["lease"]["id"])
    assert governance.usage(tenant["id"])["period_id"] == "2026-02"
    old = governance.usage(tenant["id"], period_id="2026-01")
    assert old["quotas"]["requests"]["used"] == 1
    governance.gate.finish(first["lease"]["id"])
    governance.gate.finish(feb["lease"]["id"])
    # stale active lease is cleaned and frees concurrency
    plan = governance.create_plan({"code": "conc", "name": "Conc", "max_concurrency": 1})
    governance.assign_plan(tenant["id"], plan["id"])
    lease = governance.gate.admit(principal, "m", request_id="stale1")["lease"]
    governance.gate.mark_started(lease["id"])
    with governance.store.tx() as connection:
        connection.execute(
            "UPDATE governance_leases SET expires_at = ? WHERE id = ?",
            ((now[0] - datetime.timedelta(seconds=1)).isoformat(), lease["id"]),
        )
    # admission cleans stale active and allows new request
    assert governance.gate.admit(principal, "m", request_id="stale2")["lease"]["id"]
    with governance.store._connect() as connection:
        status = connection.execute(
            "SELECT status FROM governance_leases WHERE id = ?", (lease["id"],)
        ).fetchone()["status"]
    assert status == "failed"
    result = governance.check_schedule()
    assert result["failed_active"] >= 0


def test_no_plan_legacy_gate_noop_and_key_rate_without_plan(governance_env) -> None:
    governance, billing, access, _db = governance_env
    tenant = billing.store.default_tenant()
    key = access.create_key(name="plain-key", scopes=["chat.read"], tenant_id=tenant["id"])
    principal = access.authenticate(f"Bearer {key['key']}")
    assert governance.gate.admit(principal, "m", request_id="legacy") is None
    limited = access.create_key(name="key-rate", scopes=["chat.read"], tenant_id=tenant["id"], rpm=1)
    limited_principal = access.authenticate(f"Bearer {limited['key']}")
    first = governance.gate.admit(limited_principal, "m", request_id="kr1")
    assert first["plan"] is None and first["lease"]["status"] == "pending"
    with pytest.raises(GovernanceError) as limited_error:
        governance.gate.admit(limited_principal, "m", request_id="kr2")
    assert limited_error.value.code == "rate_limit_exceeded" and limited_error.value.limit_type == "rpm"
