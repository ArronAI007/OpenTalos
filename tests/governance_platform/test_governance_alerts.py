"""Quota alerts, denial queries, audit and scheduled cleanup (019 US4)."""

from __future__ import annotations

import datetime

from governance_platform.errors import GovernanceError


def _setup(governance_env, **plan_overrides):
    governance, billing, access, _db = governance_env
    tenant = billing.store.default_tenant()
    data = {
        "code": "alert", "name": "Alert", "monthly_requests": 10,
        "overage_mode": "block",
    }
    data.update(plan_overrides)
    plan = governance.create_plan(data)
    governance.assign_plan(tenant["id"], plan["id"])
    key = access.create_key(name="alert-key", scopes=["chat.read"], tenant_id=tenant["id"])
    principal = access.authenticate(f"Bearer {key['key']}")
    return governance, billing, tenant, principal


def test_quota_threshold_alerts_dedupe_and_delivery_failure(governance_env) -> None:
    governance, billing, tenant, principal = _setup(governance_env)
    notifications = []
    webhooks = []

    def webhook_sender(url, payload):
        webhooks.append((url, payload))
        raise RuntimeError("webhook down")

    billing.alerts._notifier = lambda title, body: notifications.append((title, body))
    billing.alerts._webhook_sender = webhook_sender
    billing.alerts.set_rule(tenant["id"], {
        "channels": ["inbox", "system", "webhook"],
        "webhook_url": "https://hooks.example.test/alert",
        "enabled": True,
    })
    for index in range(8):
        lease = governance.gate.admit(principal, "m", request_id=f"a-{index}")["lease"]
        governance.gate.mark_started(lease["id"])
    # 80% threshold fires once across its configured channels
    with governance.store._connect() as connection:
        states = connection.execute(
            "SELECT * FROM governance_alert_state WHERE tenant_id = ? AND metric = 'requests' ORDER BY threshold_percent",
            (tenant["id"],),
        ).fetchall()
        events = connection.execute(
            "SELECT * FROM alert_events WHERE tenant_id = ? ORDER BY created_at", (tenant["id"],)
        ).fetchall()
    assert [row["threshold_percent"] for row in states] == [80]
    assert any(row["rule_kind"] == "plan_quota_requests_80" and row["channel"] == "inbox" for row in events)
    assert any(row["rule_kind"] == "plan_quota_requests_80" and row["channel"] == "system" for row in events)
    assert len(notifications) == 1 and "plan_quota_requests_80" in notifications[0][1]
    billing.alerts.wait_for_background(timeout=3)
    assert len(webhooks) == 1
    with governance.store._connect() as connection:
        webhook_event = connection.execute(
            "SELECT * FROM alert_events WHERE tenant_id = ? AND channel = 'webhook'", (tenant["id"],)
        ).fetchone()
    assert webhook_event["status"] == "failed" and "webhook down" in webhook_event["error"]
    # more requests under 100% do not re-trigger 80%
    for index in range(8, 9):
        lease = governance.gate.admit(principal, "m", request_id=f"a-{index}")["lease"]
        governance.gate.mark_started(lease["id"])
    with governance.store._connect() as connection:
        count = connection.execute(
            "SELECT COUNT(*) FROM governance_alert_state WHERE tenant_id = ? AND metric = 'requests'",
            (tenant["id"],),
        ).fetchone()[0]
    assert count == 1
    # 100% threshold fires once
    lease = governance.gate.admit(principal, "m", request_id="a-9")["lease"]
    governance.gate.mark_started(lease["id"])
    with governance.store._connect() as connection:
        thresholds = [r["threshold_percent"] for r in connection.execute(
            "SELECT threshold_percent FROM governance_alert_state WHERE tenant_id = ? AND metric = 'requests' ORDER BY threshold_percent",
            (tenant["id"],),
        ).fetchall()]
    assert thresholds == [80, 100]
    # verify configurable thresholds validation and update
    config = governance.update_config({"quota_alert_thresholds": [50, 100], "stale_lease_seconds": 600})
    assert config["quota_alert_thresholds"] == [50, 100] and config["stale_lease_seconds"] == 600
    for bad in (
        {"quota_alert_thresholds": [100, 80]},
        {"quota_alert_thresholds": [0]},
        {"quota_alert_thresholds": [80, 80]},
        {"stale_lease_seconds": 10},
        {"unknown": 1},
    ):
        try:
            governance.update_config(bad)
        except GovernanceError as error:
            assert error.code == "invalid_governance_config"
        else:
            raise AssertionError(f"expected invalid config: {bad}")
    events = governance.audit(action="governance.config.update")
    assert events and events[0]["tenant_id"] is None


def test_zero_limit_quota_alert_and_denials_summary(governance_env) -> None:
    governance, _billing, tenant, principal = _setup(governance_env, monthly_requests=0)
    try:
        governance.gate.admit(principal, "m", request_id="zero-1")
    except GovernanceError as error:
        assert error.code == "plan_quota_exceeded"
    with governance.store._connect() as connection:
        thresholds = [r["threshold_percent"] for r in connection.execute(
            "SELECT threshold_percent FROM governance_alert_state WHERE tenant_id = ? ORDER BY threshold_percent",
            (tenant["id"],),
        ).fetchall()]
    assert thresholds == [80, 100]
    # record billing denial for summary and filter by time/category
    governance.record_billing_denial(
        principal, "m", "wallet-1",
        __import__("billing_platform.auth", fromlist=["BillingError"]).BillingError(
            "insufficient balance", status_code=402, code="insufficient_balance"
        ),
    )
    governance.record_billing_denial(
        principal, "m", "wallet-2",
        __import__("billing_platform.auth", fromlist=["BillingError"]).BillingError(
            "budget", status_code=429, code="budget_exhausted"
        ),
    )
    summary = governance.denials(tenant["id"])
    assert summary["summary"]["plan_quota_exceeded"] == 1
    assert summary["summary"]["insufficient_balance"] == 1
    assert summary["summary"]["budget_exhausted"] == 1
    filtered = governance.denials(tenant["id"], category="budget_exhausted")
    assert len(filtered["denials"]) == 1 and filtered["denials"][0]["request_id"] == "wallet-2"
    future = (datetime.datetime.now(datetime.UTC) + datetime.timedelta(hours=1)).isoformat()
    assert governance.denials(tenant["id"], date_from=future)["denials"] == []
    try:
        governance.denials(tenant["id"], category="bogus")
    except GovernanceError as error:
        assert error.code == "invalid_denial_filter"
    else:
        raise AssertionError("expected invalid denial filter")


def test_audit_queries_and_schedule_cleanup_preserve_history(governance_env) -> None:
    governance, _billing, tenant, principal = _setup(governance_env, monthly_requests=5)
    plan = governance.store.current_plan(tenant["id"])[0]
    governance.update_plan(plan["id"], {"name": "Renamed"})
    platform_events = governance.audit(action="plan.updated")
    assert platform_events and platform_events[0]["tenant_id"] is None
    assert platform_events[0]["details"]["changed"] == ["name"]
    assigned = governance.audit(tenant_id=tenant["id"], action="plan.assigned")
    assert assigned and assigned[0]["tenant_id"] == tenant["id"]
    combined = governance.audit(tenant_id=tenant["id"], include_platform=True)
    assert any(e["tenant_id"] is None for e in combined) and any(e["tenant_id"] == tenant["id"] for e in combined)
    # create old finished lease and ensure schedule purge keeps usage/denials
    lease = governance.gate.admit(principal, "m", request_id="old-1")["lease"]
    governance.gate.mark_started(lease["id"])
    old = (datetime.datetime.now(datetime.UTC) - datetime.timedelta(days=2)).replace(microsecond=0).isoformat()
    with governance.store.tx() as connection:
        connection.execute(
            "UPDATE governance_leases SET status = 'settled', finished_at = ?, settled_at = ? WHERE id = ?",
            (old, old, lease["id"]),
        )
    usage_before = governance.usage(tenant["id"])["quotas"]["requests"]["used"]
    result = governance.check_schedule()
    assert result["purged"] >= 1
    with governance.store._connect() as connection:
        remaining = connection.execute("SELECT * FROM governance_leases WHERE id = ?", (lease["id"],)).fetchone()
    assert remaining is None
    assert governance.usage(tenant["id"])["quotas"]["requests"]["used"] == usage_before
