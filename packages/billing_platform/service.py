"""BillingService facade and gateway billing gate (017)."""

from __future__ import annotations

import datetime
import json
import math
from pathlib import Path
from typing import Any

from billing_platform.alerts import AlertService
from billing_platform.allowances import AllowanceService
from billing_platform.auth import AuthService, BillingError
from billing_platform.invoices import InvoiceService
from billing_platform.money import estimate_charge_micros, usd_to_micros
from billing_platform.payments import PaymentService, ProviderRegistry
from billing_platform.pricing import PricingService
from billing_platform.store import BillingStore
from billing_platform.wallet import WalletService, period_id_for


class BillingService:
    def __init__(
        self,
        path: Path | str,
        *,
        control_store=None,
        notifier=None,
        webhook_sender=None,
        providers: ProviderRegistry | None = None,
        clock=None,
    ) -> None:
        default_currency = "USD"
        if control_store is not None:
            try:
                default_currency = control_store.get_price_currency()
            except Exception:  # noqa: BLE001
                default_currency = "USD"
        self.store = BillingStore(path, default_currency=default_currency)
        self.control_store = control_store
        self.auth = AuthService(self.store, **({"clock": clock} if clock else {}))
        self.pricing = PricingService(self.store, control_store=control_store)
        self.wallet = WalletService(self.store)
        self.allowances = AllowanceService(self.store)
        self.invoices = InvoiceService(self.store)
        self.payments = PaymentService(self.store, self.wallet, providers)
        self.alerts = AlertService(self.store, notifier=notifier, webhook_sender=webhook_sender)
        self.on_charge_settled = None
        self.on_charge_released = None

    def default_tenant_id(self) -> str:
        return self.store.default_tenant()["id"]

    def enrich_principal(self, principal: dict[str, Any]) -> dict[str, Any]:
        enriched = dict(principal)
        if not enriched.get("tenant_id"):
            enriched["tenant_id"] = self.default_tenant_id()
        return enriched

    def check_schedule(self, moment: datetime.datetime | None = None) -> dict[str, Any]:
        """Auto-grant periodic allowances, close due past periods and purge sessions."""
        current = moment or datetime.datetime.now(datetime.UTC)
        purged_sessions = self.auth.purge_expired_sessions(current)
        tz = str(self.store.config().get("billing_timezone") or "")
        period_id = period_id_for(current, tz)
        from billing_platform.wallet import period_window

        _, period_end = period_window(period_id, tz)
        granted = 0
        for tenant in self.auth.list_tenants():
            granted += self.allowances.auto_grant(tenant["id"], period_id=period_id, period_end=period_end)
        closed: list[str] = []
        with self.store._connect() as connection:
            rows = connection.execute(
                "SELECT id, period_end FROM billing_periods WHERE status = 'open'"
            ).fetchall()
        stamp = current.astimezone(datetime.UTC).isoformat()
        for row in rows:
            if row["period_end"] <= stamp:
                self.invoices.close_period(row["id"], moment=current)
                closed.append(row["id"])
        return {
            "granted": granted, "closed": closed, "period_id": period_id,
            "purged_sessions": purged_sessions,
        }

    # ---- gateway gate --------------------------------------------------
    def _model_price_snapshot(self, model: str) -> dict[str, Any]:
        snapshot = self.pricing.resolve(model)
        if snapshot.get("priced"):
            return snapshot
        if "/" in model:
            candidate = model.split("/")[-1]
            snapshot = self.pricing.resolve(candidate)
            if snapshot.get("priced"):
                return snapshot
        raise BillingError("model is not priced", status_code=400, code="pricing_missing")

    def _available_free_micros(self, tenant_id: str, model: str | None) -> int:
        total = 0
        import datetime as _dt

        current = _dt.datetime.now(_dt.UTC).replace(microsecond=0).isoformat()
        with self.store._connect() as connection:
            rows = connection.execute(
                "SELECT * FROM free_allowance_grants WHERE tenant_id = ? AND status = 'active'"
                " AND kind = 'amount' AND (scope_model IS NULL OR scope_model = ?)"
                " AND (expires_at IS NULL OR expires_at > ?)",
                (tenant_id, model or "", current),
            ).fetchall()
        for row in rows:
            total += max(0, int(row["total_micros"]) - int(row["used_micros"]))
        return total

    def precheck(
        self,
        principal: dict[str, Any],
        payload: dict[str, Any],
        model: str,
        *,
        request_id: str,
        key_id: str | None = None,
        embedding: bool = False,
    ) -> dict[str, Any]:
        enriched = self.enrich_principal(principal)
        tenant = self.auth.get_tenant(enriched["tenant_id"])
        if tenant["status"] != "active":
            raise BillingError("tenant suspended", status_code=403, code="tenant_suspended")
        snapshot = self._model_price_snapshot(model)
        config = self.store.config()
        if embedding:
            raw_input = payload.get("input") or ""
            texts = raw_input if isinstance(raw_input, list) else [raw_input]
            total_bytes = sum(len(str(item).encode("utf-8")) for item in texts)
            estimated_input = max(1, math.ceil(total_bytes / 3))
            max_tokens = 0
        else:
            serialized = json.dumps(payload.get("messages") or payload.get("input") or payload.get("contents") or "", ensure_ascii=False)
            estimated_input = max(1, len(serialized) // 4)
            max_tokens = int(payload.get("max_tokens") or payload.get("max_output_tokens") or 4096)
        estimated = estimate_charge_micros(
            estimated_input_tokens=estimated_input,
            max_tokens=max_tokens,
            prices=snapshot["prices"],
            safety_basis_points=int(config.get("estimate_safety_basis_points") or 12000),
        )
        period_id, late = self.invoices.period_for_request()
        if self.alerts.would_exceed_hard_limit(tenant["id"], estimated):
            raise BillingError("tenant monthly hard limit exceeded", status_code=429, code="budget_exhausted")
        free_available = self._available_free_micros(tenant["id"], model)
        reserved = max(0, estimated - free_available)
        wallet = self.wallet.get_wallet(tenant["id"])
        if reserved > int(wallet["available_micros"]):
            raise BillingError("insufficient balance", status_code=402, code="insufficient_balance")
        charge = self.wallet.reserve(
            tenant_id=tenant["id"],
            key_id=key_id or enriched.get("key_id"),
            model_requested=model,
            model_resolved=model,
            request_id=request_id,
            snapshot=snapshot,
            estimated_micros=estimated,
            reserved_micros=reserved,
            period_start=period_id,
            late=late,
        )
        return {
            "charge_id": charge["id"],
            "request_id": request_id,
            "tenant_id": tenant["id"],
            "reserved_micros": reserved,
            "estimated_micros": estimated,
            "late_period": late,
            "period_id": period_id,
            "snapshot": snapshot,
        }

    def settle(self, charge_id: str, usage: dict[str, Any], *, cost_usd: float | None = None) -> dict[str, Any]:
        def consume(connection, tenant_id, model_id, gross, total_tokens, prices):
            return self.allowances.consume(connection, tenant_id, model_id, gross, total_tokens, prices)

        previous = self._charge_status(charge_id)
        result = self.wallet.settle(
            charge_id,
            input_tokens=int(usage.get("prompt_tokens") or usage.get("input_tokens") or 0),
            output_tokens=int(usage.get("completion_tokens") or usage.get("output_tokens") or 0),
            cached_tokens=int(usage.get("cached_tokens") or (usage.get("prompt_tokens_details") or {}).get("cached_tokens") or 0),
            reasoning_tokens=int(usage.get("reasoning_tokens") or (usage.get("completion_tokens_details") or {}).get("reasoning_tokens") or 0),
            cost_micros=usd_to_micros(cost_usd),
            allowance_consumer=consume,
            alerts_hook=self.alerts.check,
        )
        if previous != "settled" and result.get("status") == "settled" and self.on_charge_settled is not None:
            try:
                self.on_charge_settled(result)
            except Exception:  # noqa: BLE001, S110 - hooks must not change billing result
                pass
        return result

    def _charge_status(self, charge_id: str) -> str | None:
        with self.store._connect() as connection:
            row = connection.execute(
                "SELECT status FROM billing_charges WHERE id = ?", (charge_id,)
            ).fetchone()
        return str(row["status"]) if row is not None else None

    def release(self, charge_id: str) -> dict[str, Any]:
        previous = self._charge_status(charge_id)
        result = self.wallet.release(charge_id)
        if previous != "released" and result.get("status") == "released" and self.on_charge_released is not None:
            try:
                self.on_charge_released(result)
            except Exception:  # noqa: BLE001, S110
                pass
        return result


def attach_billing_context(req_ctx: dict[str, Any], gate: BillingService, reservation: dict[str, Any]) -> None:
    if req_ctx is not None:
        req_ctx["billing"] = {"service": gate, **reservation}


def settle_billing_context(req_ctx: dict[str, Any] | None, usage: dict[str, Any], *, cost_usd: float | None = None) -> None:
    if not req_ctx:
        return
    info = req_ctx.get("billing")
    if not info:
        return
    service: BillingService = info["service"]
    try:
        service.settle(info["charge_id"], usage, cost_usd=cost_usd)
    except Exception:  # noqa: BLE001, S110 - billing must not crash responses after serving
        pass
    req_ctx.pop("billing", None)


def release_billing_context(req_ctx: dict[str, Any] | None) -> None:
    if not req_ctx:
        return
    info = req_ctx.get("billing")
    if not info:
        return
    service: BillingService = info["service"]
    try:
        service.release(info["charge_id"])
    except Exception:  # noqa: BLE001, S110
        pass
    req_ctx.pop("billing", None)
