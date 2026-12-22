"""Tenant budgets, deduplicated alerts and notification channels (017 US6)."""

from __future__ import annotations

import datetime

import pytest

from billing_platform.auth import BillingError
from billing_platform.service import BillingService
from billing_platform.store import BillingStore


def test_budget_rule_validation(service) -> None:
    tenant_id = service.store.default_tenant()["id"]
    for payload in (
        {"monthly_soft_micros": 200, "hard_limit_micros": 100},
        {"low_balance_micros": -1},
        {"channels": ["bogus"]},
        {"channels": ["webhook"], "webhook_url": "http://127.0.0.1:9999/hook"},
        {"channels": ["webhook"], "webhook_url": "https://localhost/hook"},
        {"channels": ["webhook"], "webhook_url": "ftp://example.test/x"},
        {"channels": ["webhook"]},
    ):
        with pytest.raises(BillingError):
            service.alerts.set_rule(tenant_id, payload)


def test_alert_threshold_dedupe_recovery_and_sanitization(db_path, control_store) -> None:
    notified: list[tuple[str, str]] = []
    webhooks: list[tuple[str, dict]] = []

    def failing_sender(url, payload):
        webhooks.append((url, payload))
        raise RuntimeError("failed https://user:secret@hook.test token=abc123")

    service = BillingService(
        db_path, control_store=control_store,
        notifier=lambda title, body: notified.append((title, body)),
        webhook_sender=failing_sender,
    )
    tenant_id = service.store.default_tenant()["id"]
    service.alerts.set_rule(tenant_id, {
        "low_balance_micros": 1_000,
        "monthly_soft_micros": 2_000,
        "hard_limit_micros": 5_000,
        "channels": ["inbox", "system", "webhook"],
        "webhook_url": "https://hooks.example.test/billing",
    })
    events = service.alerts.check(tenant_id)
    kinds = {event["rule_kind"] for event in events}
    assert "low_balance" in kinds
    assert notified, "system channel should call notifier"
    service.alerts.wait_for_background()
    stored = service.alerts.list_alerts(tenant_id)
    assert any(
        event["channel"] == "webhook" and event["status"] == "failed" for event in stored
    )
    for event in stored:
        if event.get("error"):
            assert "secret" not in event["error"] and "abc123" not in event["error"]
    # dedupe within the same period
    again = service.alerts.check(tenant_id)
    assert [e for e in again if e["rule_kind"] == "low_balance"] == []
    # recovery resets low balance trigger
    service.wallet.adjust(tenant_id, amount_micros=50_000, direction="credit", reason="topup", idempotency="top-1")
    assert service.alerts.check(tenant_id) == []
    service.wallet.adjust(tenant_id, amount_micros=49_500, direction="debit", reason="spend", idempotency="spend-2")
    recovered = service.alerts.check(tenant_id)
    assert any(e["rule_kind"] == "low_balance" for e in recovered)
    # records persisted and scrubbed
    alerts = service.alerts.list_alerts(tenant_id)
    assert alerts and all("secret" not in str(a) for a in alerts)
    assert all(not (a["error"] and "abc123" in a["error"]) for a in alerts)


def test_monthly_thresholds_and_hard_limit_helper(service) -> None:
    tenant_id = service.store.default_tenant()["id"]
    service.wallet.adjust(tenant_id, amount_micros=100_000, direction="credit", reason="seed", idempotency="seed-month")
    service.alerts.set_rule(tenant_id, {
        "monthly_soft_micros": 100, "hard_limit_micros": 200, "enabled": True,
        "channels": ["inbox"],
    })
    snapshot = {
        "priced": True, "source": "fixed", "explicit_free": False,
        "prices": {"input_per_mtok_micros": 1_000_000, "output_per_mtok_micros": 1_000_000},
        "captured_at": "2026-12-22T00:00:00+00:00",
    }
    period_id = service.invoices.current_period_id()
    for index, tokens in enumerate((150, 60)):
        charge = service.wallet.reserve(
            tenant_id=tenant_id, key_id="k", model_requested="m", model_resolved="m",
            request_id=f"spend-{index + 1}", snapshot=snapshot, estimated_micros=tokens,
            reserved_micros=tokens, period_start=period_id,
        )
        service.wallet.settle(charge["id"], input_tokens=tokens, output_tokens=0, cost_micros=10,
                              alerts_hook=service.alerts.check)
    alerts = service.alerts.list_alerts(tenant_id)
    kinds = {a["rule_kind"] for a in alerts}
    assert "monthly_soft" in kinds and "hard_limit" in kinds
    assert service.alerts.period_spend(tenant_id, period_id) == 210
    assert service.alerts.would_exceed_hard_limit(tenant_id, 10) is True
    service.alerts.set_rule(tenant_id, {"monthly_soft_micros": 100, "hard_limit_micros": 1000, "enabled": True})
    assert service.alerts.would_exceed_hard_limit(tenant_id, 10) is False
    # disabled rule disables hard limit
    service.alerts.set_rule(tenant_id, {"monthly_soft_micros": 100, "hard_limit_micros": 200, "enabled": False})
    assert service.alerts.would_exceed_hard_limit(tenant_id, 10_000) is False


def test_webhook_delivery_is_async_and_non_blocking(db_path, control_store) -> None:
    import threading
    import time

    release = threading.Event()

    def slow_sender(url, payload):
        release.wait(timeout=2)
        return {"ok": True}

    service = BillingService(db_path, control_store=control_store, webhook_sender=slow_sender)
    tenant_id = service.store.default_tenant()["id"]
    service.alerts.set_rule(tenant_id, {
        "low_balance_micros": 1_000,
        "channels": ["webhook"],
        "webhook_url": "https://hooks.example.test/billing",
    })
    started = time.monotonic()
    events = service.alerts.check(tenant_id)
    elapsed = time.monotonic() - started
    assert elapsed < 0.5, "alert check must not wait for webhook delivery"
    assert any(event["channel"] == "webhook" and event["status"] == "queued" for event in events)
    release.set()
    service.alerts.wait_for_background()
    stored = service.alerts.list_alerts(tenant_id)
    assert stored[0]["status"] == "sent"
