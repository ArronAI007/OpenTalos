"""Billing HTTP API: tenants, members, wallet, pricing, statements, payments (017)."""

from __future__ import annotations

import os
from typing import Any, Literal

from fastapi import APIRouter, HTTPException, Request, Response
from pydantic import BaseModel, Field

from billing_principal import resolve_principal, token_from_request
from billing_platform.auth import BillingError, has_permission
from billing_platform.wallet import period_id_for


class LoginBody(BaseModel):
    username: str = Field(min_length=1, max_length=64)
    password: str = Field(min_length=1, max_length=200)


class TenantCreateBody(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    currency: str | None = Field(default=None, min_length=3, max_length=3)
    timezone: str = ""
    owner_username: str | None = None
    owner_password: str | None = None


class TenantUpdateBody(BaseModel):
    name: str | None = None
    status: Literal["active", "suspended", "pending_delete"] | None = None
    currency: str | None = None
    timezone: str | None = None


class MemberCreateBody(BaseModel):
    username: str = Field(min_length=3, max_length=64)
    display_name: str = ""
    password: str = Field(min_length=6, max_length=200)
    role: Literal["owner", "admin", "billing", "member", "viewer"] = "member"
    tenant_id: str | None = None


class MemberUpdateBody(BaseModel):
    display_name: str | None = None
    role: Literal["owner", "admin", "billing", "member", "viewer"] | None = None
    status: Literal["active", "disabled"] | None = None
    password: str | None = None


class AdjustBody(BaseModel):
    amount_micros: int = Field(gt=0)
    direction: Literal["credit", "debit"]
    reason: str = Field(min_length=1, max_length=200)
    idempotency_key: str | None = None


class PriceBody(BaseModel):
    input_per_mtok_micros: int = Field(default=0, ge=0)
    output_per_mtok_micros: int = Field(default=0, ge=0)
    cached_per_mtok_micros: int = Field(default=0, ge=0)
    reasoning_per_mtok_micros: int = Field(default=0, ge=0)
    markup_basis_points: int | None = Field(default=None, ge=0)
    explicit_free: bool = False
    effective_from: str | None = None


class AllowanceBody(BaseModel):
    kind: Literal["amount", "tokens"]
    total_micros: int = Field(default=0, ge=0)
    total_tokens: int = Field(default=0, ge=0)
    scope_model: str | None = None
    period_type: Literal["once", "monthly", "weekly"] = "once"
    expires_at: str | None = None
    source: Literal["manual", "auto"] = "manual"
    note: str = ""


class AllowanceRulesBody(BaseModel):
    rules: list[dict[str, Any]]


class ClosePeriodBody(BaseModel):
    period_id: str | None = None


class InvoiceCreateBody(BaseModel):
    statement_id: str = Field(min_length=1)
    amount_micros: int = Field(gt=0)
    note: str = ""


class InvoiceUpdateBody(BaseModel):
    status: Literal["requested", "issued", "void"] | None = None
    note: str | None = None
    void_reason: str | None = None


class OrderCreateBody(BaseModel):
    amount_micros: int = Field(gt=0)
    method: str = "manual"
    note: str = ""


class OrderConfirmBody(BaseModel):
    external_txn_id: str = Field(min_length=1, max_length=200)
    amount_micros: int | None = None
    note: str = ""


class RefundBody(BaseModel):
    amount_micros: int = Field(gt=0)
    reason: str = ""


class ReconcileBody(BaseModel):
    channel: str = Field(min_length=1, max_length=64)
    rows: list[dict[str, Any]]
    period_start: str
    period_end: str


class BudgetBody(BaseModel):
    monthly_soft_micros: int | None = None
    hard_limit_micros: int | None = None
    low_balance_micros: int | None = None
    channels: list[Literal["inbox", "system", "webhook"]] = ["inbox"]
    webhook_url: str | None = None
    enabled: bool = True


class BillingConfigBody(BaseModel):
    default_markup_basis_points: int | None = None
    billing_timezone: str | None = None
    estimate_safety_basis_points: int | None = None
    session_ttl_seconds: int | None = None
    order_ttl_seconds: int | None = None
    free_grant_rules: list[dict[str, Any]] | None = None


def create_billing_router(billing, *, identity=None, access_store=None) -> APIRouter:
    router = APIRouter(prefix="/api/billing", tags=["billing"])

    def _err(error: BillingError) -> HTTPException:
        detail = f"{error.code}: {error.detail}" if error.code else error.detail
        return HTTPException(error.status_code, detail)

    def _call(fn):
        try:
            return fn()
        except BillingError as error:
            raise _err(error) from error

    def _token(request: Request) -> str | None:
        return token_from_request(request)

    def _principal(request: Request) -> dict[str, Any]:
        return resolve_principal(billing, request)

    def _require(principal: dict[str, Any], permission: str) -> None:
        if principal.get("kind") == "admin_key":
            if "admin.tenant" in (principal.get("scopes") or []):
                return
            raise HTTPException(403, "forbidden")
        try:
            billing.auth.require(principal, permission)
        except BillingError as error:
            raise _err(error) from error

    def _platform_principal(request: Request) -> dict[str, Any]:
        try:
            return _principal(request)
        except HTTPException as error:
            if access_store is None:
                raise
            token = _token(request)
            if not token or token.startswith("ok_issuer_"):
                raise
            try:
                key = access_store.authenticate(f"Bearer {token}")
            except Exception:  # noqa: BLE001
                raise error
            if key.get("kind") == "issuer" or "admin.tenant" not in (key.get("scopes") or []):
                raise error
            return {
                "kind": "admin_key", "role": "admin_key", "tenant_id": key.get("tenant_id"),
                "member_id": None, "local": False, "permissions": ["platform.manage", "admin.tenant"],
                "scopes": key.get("scopes") or [], "actor_type": "admin_key",
                "actor_label": f"key:{(key.get('key_prefix') or '')[:12]}",
                "username": f"key:{(key.get('key_prefix') or '')[:12]}",
            }

    def _is_platform(principal: dict[str, Any]) -> bool:
        if principal.get("kind") == "admin_key":
            return "admin.tenant" in (principal.get("scopes") or [])
        return billing.auth.is_platform_admin(principal)

    def _tenant_id(principal: dict[str, Any]) -> str:
        return principal["tenant_id"]

    # ---- auth ----------------------------------------------------------
    @router.post("/auth/login")
    async def login(body: LoginBody, request: Request, response: Response) -> dict[str, Any]:
        host = request.client.host if request.client else ""
        proxy_headers = {"x-forwarded-for", "x-forwarded-host", "forwarded", "x-real-ip"}
        local_request = bool(
            host in {"127.0.0.1", "::1", "localhost", "testclient"}
            and not (proxy_headers & {key.lower() for key in request.headers.keys()})
        )
        result = _call(lambda: billing.auth.login(body.username, body.password, local_request=local_request))
        ttl = int(billing.store.config().get("session_ttl_seconds") or 43200)
        response.set_cookie(
            "opentalos_billing_session",
            result["token"],
            max_age=ttl,
            httponly=True,
            samesite="strict",
            path="/",
        )
        return result

    @router.post("/auth/logout")
    async def logout(request: Request, response: Response) -> dict[str, Any]:
        billing.auth.logout(_token(request))
        response.delete_cookie("opentalos_billing_session", path="/")
        return {"ok": True}

    @router.get("/auth/me")
    async def me(request: Request) -> dict[str, Any]:
        principal = _principal(request)
        return {
            "member": {k: v for k, v in principal["member"].items() if k != "password_hash"},
            "tenant": principal["tenant"],
            "role": principal["role"],
            "permissions": principal["permissions"],
            "local": bool(principal.get("local")),
            "platform_admin": bool(billing.auth.is_platform_admin(principal)),
        }

    # ---- tenants & members --------------------------------------------
    @router.get("/tenants")
    async def list_tenants(request: Request) -> dict[str, Any]:
        principal = _platform_principal(request)
        if _is_platform(principal):
            return {"tenants": _call(lambda: billing.auth.list_tenants())}
        return {"tenants": [principal["tenant"]]}

    @router.post("/tenants", status_code=201)
    async def create_tenant(body: TenantCreateBody, request: Request) -> dict[str, Any]:
        principal = _platform_principal(request)
        _require(principal, "platform.manage")
        return _call(
            lambda: billing.auth.create_tenant(
                name=body.name, currency=body.currency, timezone=body.timezone,
                actor=principal, owner_username=body.owner_username,
                owner_password=body.owner_password,
            )
        )

    @router.patch("/tenants/{tenant_id}")
    async def update_tenant(tenant_id: str, body: TenantUpdateBody, request: Request) -> dict[str, Any]:
        principal = _platform_principal(request)
        if not principal.get("local"):
            if principal.get("tenant_id") == tenant_id and principal.get("kind") != "admin_key":
                _require(principal, "tenant.manage")
            else:
                _require(principal, "platform.manage")
        updated = _call(lambda: billing.auth.update_tenant(principal, tenant_id, **body.model_dump(exclude_unset=True)))
        if body.status in {"suspended", "pending_delete"} and identity is not None:
            try:
                identity.issuers.revoke_tenant_short_keys(
                    tenant_id, actor_type=principal.get("actor_type", "member"),
                    actor_member_id=principal.get("member_id"), actor_label=principal.get("actor_label"),
                )
            except Exception:  # noqa: BLE001
                pass
        return updated

    @router.get("/members")
    async def list_members(request: Request) -> dict[str, Any]:
        principal = _principal(request)
        _require(principal, "billing.read")
        return {"members": _call(lambda: billing.auth.list_members(_tenant_id(principal)))}

    @router.post("/members", status_code=201)
    async def create_member(body: MemberCreateBody, request: Request) -> dict[str, Any]:
        principal = _principal(request)
        return _call(
            lambda: billing.auth.create_member(
                principal, username=body.username, display_name=body.display_name,
                password=body.password, role=body.role, tenant_id=body.tenant_id,
            )
        )

    @router.patch("/members/{member_id}")
    async def update_member(member_id: str, body: MemberUpdateBody, request: Request) -> dict[str, Any]:
        principal = _principal(request)
        return _call(lambda: billing.auth.update_member(principal, member_id, **body.model_dump(exclude_unset=True)))

    @router.delete("/members/{member_id}")
    async def delete_member(member_id: str, request: Request) -> dict[str, Any]:
        principal = _principal(request)
        return {"ok": _call(lambda: billing.auth.delete_member(principal, member_id))}

    # ---- wallet --------------------------------------------------------
    @router.get("/wallet")
    async def get_wallet(request: Request) -> dict[str, Any]:
        principal = _principal(request)
        _require(principal, "billing.read")
        return _call(lambda: billing.wallet.get_wallet(_tenant_id(principal)))

    @router.get("/ledger")
    async def get_ledger(
        request: Request, limit: int = 50, entry_type: str | None = None, ref_type: str | None = None
    ) -> dict[str, Any]:
        principal = _principal(request)
        _require(principal, "billing.read")
        return {
            "entries": _call(
                lambda: billing.wallet.ledger(
                    _tenant_id(principal), limit=limit, entry_type=entry_type, ref_type=ref_type
                )
            )
        }

    @router.post("/wallet/adjust")
    async def adjust_wallet(body: AdjustBody, request: Request) -> dict[str, Any]:
        principal = _principal(request)
        _require(principal, "billing.manage")
        result = _call(
            lambda: billing.wallet.adjust(
                _tenant_id(principal), amount_micros=body.amount_micros, direction=body.direction,
                reason=body.reason, operator_member_id=principal.get("member_id"),
                idempotency=body.idempotency_key,
            )
        )
        try:
            billing.alerts.check(_tenant_id(principal))
        except Exception:  # noqa: BLE001
            pass
        return result

    @router.post("/wallet/verify")
    async def verify_wallet(request: Request) -> dict[str, Any]:
        principal = _principal(request)
        _require(principal, "billing.read")
        return _call(lambda: billing.wallet.verify_ledger(_tenant_id(principal)))

    # ---- pricing -------------------------------------------------------
    @router.get("/prices")
    async def list_prices(request: Request, model_id: str | None = None) -> dict[str, Any]:
        principal = _principal(request)
        _require(principal, "billing.read")
        return {"prices": _call(lambda: billing.pricing.list_prices(model_id))}

    @router.get("/prices/resolved/{model_id:path}")
    async def resolved_price(model_id: str, request: Request) -> dict[str, Any]:
        principal = _principal(request)
        _require(principal, "billing.read")
        return _call(lambda: billing.pricing.resolve(model_id))

    @router.put("/prices/{model_id:path}")
    async def set_price(model_id: str, body: PriceBody, request: Request) -> dict[str, Any]:
        principal = _principal(request)
        _require(principal, "pricing.manage")
        return _call(
            lambda: billing.pricing.set_price(
                model_id,
                input_per_mtok_micros=body.input_per_mtok_micros,
                output_per_mtok_micros=body.output_per_mtok_micros,
                cached_per_mtok_micros=body.cached_per_mtok_micros,
                reasoning_per_mtok_micros=body.reasoning_per_mtok_micros,
                markup_basis_points=body.markup_basis_points,
                explicit_free=body.explicit_free,
                effective_from=body.effective_from,
                actor_member_id=principal.get("member_id"),
            )
        )

    # ---- allowances ----------------------------------------------------
    @router.get("/allowances")
    async def list_allowances(request: Request) -> dict[str, Any]:
        principal = _principal(request)
        _require(principal, "billing.read")
        return {
            "allowances": _call(lambda: billing.allowances.list_allowances(_tenant_id(principal))),
            "rules": billing.allowances.grant_rules(),
        }

    @router.post("/allowances", status_code=201)
    async def grant_allowance(body: AllowanceBody, request: Request) -> dict[str, Any]:
        principal = _principal(request)
        _require(principal, "billing.manage")
        return _call(
            lambda: billing.allowances.grant(
                _tenant_id(principal), kind=body.kind, total_micros=body.total_micros,
                total_tokens=body.total_tokens, scope_model=body.scope_model,
                period_type=body.period_type, expires_at=body.expires_at,
                source=body.source, actor_member_id=principal.get("member_id"), note=body.note,
            )
        )

    @router.delete("/allowances/{grant_id}")
    async def revoke_allowance(grant_id: str, request: Request) -> dict[str, Any]:
        principal = _principal(request)
        _require(principal, "billing.manage")
        return _call(lambda: billing.allowances.revoke(_tenant_id(principal), grant_id, principal.get("member_id")))

    @router.put("/allowances/rules")
    async def set_allowance_rules(body: AllowanceRulesBody, request: Request) -> dict[str, Any]:
        principal = _principal(request)
        _require(principal, "billing.manage")
        return {"rules": _call(lambda: billing.allowances.set_grant_rules(body.rules, principal.get("member_id")))}

    # ---- statements & invoices ----------------------------------------
    @router.get("/statements")
    async def list_statements(request: Request, period_id: str | None = None) -> dict[str, Any]:
        principal = _principal(request)
        _require(principal, "billing.read")
        return {"statements": _call(lambda: billing.invoices.list_statements(_tenant_id(principal), period_id=period_id))}

    @router.get("/statements/{statement_id}")
    async def get_statement(statement_id: str, request: Request) -> dict[str, Any]:
        principal = _principal(request)
        _require(principal, "billing.read")
        statement = _call(lambda: billing.invoices.get_statement(_tenant_id(principal), statement_id))
        if billing.auth.is_platform_admin(principal):
            statement["internal"] = _call(
                lambda: billing.invoices.internal_summary(_tenant_id(principal), statement_id)
            )
        return statement

    @router.get("/statements/{statement_id}/export")
    async def export_statement(statement_id: str, request: Request, format: str = "csv") -> Response:
        principal = _principal(request)
        _require(principal, "billing.read")
        if format not in {"csv", "markdown"}:
            raise HTTPException(400, "format must be csv or markdown")
        content, media_type = _call(
            lambda: billing.invoices.export_statement(_tenant_id(principal), statement_id, format)
        )
        return Response(content=content, media_type=media_type)

    @router.post("/periods/close")
    async def close_period(body: ClosePeriodBody, request: Request) -> dict[str, Any]:
        principal = _principal(request)
        _require(principal, "platform.manage")
        return _call(
            lambda: billing.invoices.close_period(body.period_id, actor_member_id=principal.get("member_id"))
        )

    @router.get("/invoices")
    async def list_invoices(request: Request, statement_id: str | None = None) -> dict[str, Any]:
        principal = _principal(request)
        _require(principal, "billing.read")
        return {"invoices": _call(lambda: billing.invoices.list_invoices(_tenant_id(principal), statement_id=statement_id))}

    @router.post("/invoices", status_code=201)
    async def create_invoice(body: InvoiceCreateBody, request: Request) -> dict[str, Any]:
        principal = _principal(request)
        _require(principal, "billing.read")
        return _call(
            lambda: billing.invoices.create_invoice_request(
                _tenant_id(principal), statement_id=body.statement_id,
                amount_micros=body.amount_micros, requested_by_member_id=principal.get("member_id"),
                note=body.note,
            )
        )

    @router.patch("/invoices/{invoice_id}")
    async def update_invoice(invoice_id: str, body: InvoiceUpdateBody, request: Request) -> dict[str, Any]:
        principal = _principal(request)
        _require(principal, "invoices.manage")
        return _call(
            lambda: billing.invoices.update_invoice(
                _tenant_id(principal), invoice_id, status=body.status, note=body.note,
                operator_member_id=principal.get("member_id"), void_reason=body.void_reason,
            )
        )

    # ---- orders, callbacks, refunds -----------------------------------
    @router.post("/orders", status_code=201)
    async def create_order(body: OrderCreateBody, request: Request) -> dict[str, Any]:
        principal = _principal(request)
        _require(principal, "recharge.create")
        return _call(
            lambda: billing.payments.create_order(
                _tenant_id(principal), amount_micros=body.amount_micros, method=body.method,
                note=body.note, actor_member_id=principal.get("member_id"),
            )
        )

    @router.get("/orders")
    async def list_orders(request: Request, status: str | None = None, limit: int = 50) -> dict[str, Any]:
        principal = _principal(request)
        _require(principal, "billing.read")
        return {"orders": _call(lambda: billing.payments.list_orders(_tenant_id(principal), status=status, limit=limit))}

    @router.post("/orders/{order_id}/confirm")
    async def confirm_order(order_id: str, body: OrderConfirmBody, request: Request) -> dict[str, Any]:
        principal = _principal(request)
        _require(principal, "billing.manage")
        result = _call(
            lambda: billing.payments.confirm_order(
                _tenant_id(principal), order_id, external_txn_id=body.external_txn_id,
                amount_micros=body.amount_micros, note=body.note,
                operator_member_id=principal.get("member_id"),
            )
        )
        try:
            billing.alerts.check(_tenant_id(principal))
        except Exception:  # noqa: BLE001
            pass
        return result

    @router.post("/payments/callback/{provider}")
    async def payment_callback(provider: str, request: Request) -> dict[str, Any]:
        body = await request.body()
        headers = {key.lower(): value for key, value in request.headers.items()}
        return _call(lambda: billing.payments.handle_callback(provider, headers, body))

    @router.post("/orders/{order_id}/refund")
    async def refund_order(order_id: str, body: RefundBody, request: Request) -> dict[str, Any]:
        principal = _principal(request)
        _require(principal, "billing.manage")
        return _call(
            lambda: billing.payments.refund_order(
                _tenant_id(principal), order_id, amount_micros=body.amount_micros,
                reason=body.reason, operator_member_id=principal.get("member_id"),
            )
        )

    @router.get("/refunds")
    async def list_refunds(request: Request, order_id: str | None = None) -> dict[str, Any]:
        principal = _principal(request)
        _require(principal, "billing.read")
        return {"refunds": _call(lambda: billing.payments.list_refunds(_tenant_id(principal), order_id=order_id))}

    @router.get("/reconciliation/export")
    async def export_reconciliation(
        request: Request, period_start: str, period_end: str
    ) -> Response:
        principal = _principal(request)
        _require(principal, "billing.manage")
        content, media_type = _call(
            lambda: billing.payments.export_reconciliation(
                _tenant_id(principal), period_start=period_start, period_end=period_end
            )
        )
        return Response(content=content, media_type=media_type)

    @router.post("/reconciliation")
    async def create_reconciliation(body: ReconcileBody, request: Request) -> dict[str, Any]:
        principal = _principal(request)
        _require(principal, "billing.manage")
        return _call(
            lambda: billing.payments.reconcile(
                _tenant_id(principal), channel=body.channel, rows=body.rows,
                period_start=body.period_start, period_end=body.period_end,
                actor_member_id=principal.get("member_id"),
            )
        )

    # ---- budget & alerts ----------------------------------------------
    @router.put("/budget")
    async def set_budget(body: BudgetBody, request: Request) -> dict[str, Any]:
        principal = _principal(request)
        _require(principal, "billing.manage")
        return _call(
            lambda: billing.alerts.set_rule(
                _tenant_id(principal), body.model_dump(), principal.get("member_id")
            )
        )

    @router.get("/budget")
    async def get_budget(request: Request) -> dict[str, Any]:
        principal = _principal(request)
        _require(principal, "billing.read")
        rule = billing.alerts.get_rule(_tenant_id(principal))
        tz = str(billing.store.config().get("billing_timezone") or "")
        period_id = period_id_for(
            __import__("datetime").datetime.now(__import__("datetime").timezone.utc), tz
        )
        return {
            "rule": rule,
            "period_id": period_id,
            "period_spend_micros": billing.alerts.period_spend(_tenant_id(principal), period_id),
        }

    @router.get("/alerts")
    async def list_alerts(request: Request, limit: int = 50) -> dict[str, Any]:
        principal = _principal(request)
        _require(principal, "billing.read")
        return {"alerts": _call(lambda: billing.alerts.list_alerts(_tenant_id(principal), limit=limit))}

    # ---- config --------------------------------------------------------
    @router.get("/audit")
    async def list_audit(request: Request, limit: int = 100) -> dict[str, Any]:
        principal = _principal(request)
        _require(principal, "billing.read")
        return {"audit": _call(lambda: billing.auth.list_audit(_tenant_id(principal), limit=limit))}

    @router.get("/config")
    async def get_config(request: Request) -> dict[str, Any]:
        principal = _platform_principal(request)
        _require(principal, "billing.read")
        return billing.store.config()

    @router.put("/config")
    async def set_config(body: BillingConfigBody, request: Request) -> dict[str, Any]:
        principal = _platform_principal(request)
        _require(principal, "platform.manage")
        data = body.model_dump(exclude_unset=True)
        if "billing_timezone" in data and data["billing_timezone"]:
            from zoneinfo import ZoneInfo

            try:
                ZoneInfo(str(data["billing_timezone"]))
            except Exception as error:
                raise HTTPException(400, "billing_timezone must be a valid IANA timezone") from error
        for non_negative in (
            "default_markup_basis_points", "estimate_safety_basis_points",
            "session_ttl_seconds", "order_ttl_seconds",
        ):
            if non_negative in data and data[non_negative] is not None:
                if int(data[non_negative]) < 0:
                    raise HTTPException(400, f"{non_negative} must be non-negative")
                billing.store.set_config(non_negative, int(data[non_negative]))
        if "billing_timezone" in data:
            billing.store.set_config("billing_timezone", data["billing_timezone"] or "")
        if "free_grant_rules" in data and data["free_grant_rules"] is not None:
            _call(lambda: billing.allowances.set_grant_rules(data["free_grant_rules"], principal.get("member_id")))
        return billing.store.config()

    return router
