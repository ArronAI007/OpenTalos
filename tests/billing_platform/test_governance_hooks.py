"""Billing/Auth hook slots for governance integration (019 T009)."""

from __future__ import annotations

from billing_platform.service import BillingService


def test_tenant_created_hook(tmp_path) -> None:
    billing = BillingService(tmp_path / "hooks.db")
    calls: list[tuple[str, dict]] = []
    billing.auth.tenant_created_hook = lambda tenant_id, actor: calls.append((tenant_id, actor))
    tenant = billing.auth.create_tenant(name="Hooked", owner_username="h-owner", owner_password="secret1")
    assert len(calls) == 1 and calls[0][0] == tenant["id"]


def test_settle_and_release_hooks_fire_once(tmp_path) -> None:
    billing = BillingService(tmp_path / "hooks.db")
    tenant = billing.default_tenant_id()
    billing.wallet.adjust(tenant, amount_micros=1_000_000, direction="credit", reason="seed", idempotency="seed")
    billing.pricing.set_price("m", input_per_mtok_micros=1_000_000, output_per_mtok_micros=1_000_000)
    settled: list[dict] = []
    released: list[dict] = []
    billing.on_charge_settled = lambda charge: settled.append(charge)
    billing.on_charge_released = lambda charge: released.append(charge)
    principal = billing.auth.local_principal()
    reservation = billing.precheck(principal, {"messages": "hi"}, "m", request_id="req-hook-1", key_id=None)
    billing.settle(reservation["charge_id"], {"prompt_tokens": 1, "completion_tokens": 1})
    billing.settle(reservation["charge_id"], {"prompt_tokens": 1, "completion_tokens": 1})
    assert len(settled) == 1 and settled[0]["request_id"] == "req-hook-1"
    assert settled[0]["charge_micros"] == 2
    second = billing.precheck(principal, {"messages": "hi"}, "m", request_id="req-hook-2", key_id=None)
    billing.release(second["charge_id"])
    billing.release(second["charge_id"])
    assert len(released) == 1 and released[0]["request_id"] == "req-hook-2"
    # a settled charge is not released/hooked again
    billing.release(reservation["charge_id"])
    assert len(released) == 1
