"""Governance HTTP API: plans, assignments, usage, denials, audit and config (019)."""

from __future__ import annotations

from typing import Any, Literal

from admin_auth import (
    client_ip,
    is_platform_principal,
    require_admin,
    resolve_admin_principal,
)
from billing_platform.auth import BillingError
from fastapi import APIRouter, HTTPException, Query, Request
from governance_platform.errors import GovernanceError
from pydantic import BaseModel, ConfigDict, Field


class PlanCreateBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    code: str = Field(min_length=2, max_length=32)
    name: str = Field(min_length=1, max_length=80)
    description: str = Field(default="", max_length=300)
    is_default: bool = False
    allowed_models: list[str] = Field(default_factory=list)
    monthly_requests: int | None = Field(default=None, ge=0)
    monthly_tokens: int | None = Field(default=None, ge=0)
    monthly_cost_micros: int | None = Field(default=None, ge=0)
    rpm: int | None = Field(default=None, ge=1)
    tpm: int | None = Field(default=None, ge=1)
    max_concurrency: int | None = Field(default=None, ge=1)
    model_rate_limits: list[dict[str, Any]] = Field(default_factory=list)
    overage_mode: Literal["block", "wallet"] = "block"


class PlanUpdateBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    code: str | None = None
    name: str | None = Field(default=None, min_length=1, max_length=80)
    description: str | None = Field(default=None, max_length=300)
    is_default: bool | None = None
    allowed_models: list[str] | None = None
    monthly_requests: int | None = Field(default=None, ge=0)
    monthly_tokens: int | None = Field(default=None, ge=0)
    monthly_cost_micros: int | None = Field(default=None, ge=0)
    rpm: int | None = Field(default=None, ge=1)
    tpm: int | None = Field(default=None, ge=1)
    max_concurrency: int | None = Field(default=None, ge=1)
    model_rate_limits: list[dict[str, Any]] | None = None
    overage_mode: Literal["block", "wallet"] | None = None


class AssignmentBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    plan_id: str | None = None
    reason: str = Field(default="", max_length=200)


class GovernanceConfigBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    quota_alert_thresholds: list[int] | None = None
    stale_lease_seconds: int | None = None


def create_governance_router(governance, billing=None, access_store=None) -> APIRouter:
    billing = billing or governance.billing
    access_store = access_store or governance.access_store
    router = APIRouter(prefix="/api/governance", tags=["governance"])

    def _err(error: GovernanceError | BillingError) -> HTTPException:
        detail = f"{error.code}: {error.detail}" if error.code else error.detail
        return HTTPException(error.status_code, detail)

    def _call(fn):
        try:
            return fn()
        except (GovernanceError, BillingError) as error:
            raise _err(error) from error

    def _principal(request: Request) -> dict[str, Any]:
        return resolve_admin_principal(billing, access_store, request, force_recheck=False)

    def _deny(
        request: Request, principal: dict[str, Any] | None, reason: str,
        tenant_id: str | None = None,
    ) -> None:
        principal = principal or {}
        try:
            billing.store.audit(
                tenant_id or principal.get("tenant_id") or billing.default_tenant_id(),
                principal.get("member_id") if principal.get("kind") != "admin_key" else None,
                "admin.denied", {"reason": reason},
                actor_type=principal.get("actor_type", "system"),
                actor_label=principal.get("actor_label") or principal.get("username"),
                result="denied", reason=reason, client_ip=client_ip(request),
            )
        except Exception:  # noqa: BLE001, S110
            pass

    def _platform(request: Request) -> dict[str, Any]:
        principal = _principal(request)
        try:
            require_admin(
                principal, permission="platform.manage", scopes=("admin.tenant",),
                roles=("owner", "admin"), billing=billing,
            )
            allowed = is_platform_principal(principal, billing)
        except BillingError:
            allowed = False
        if not allowed:
            _deny(request, principal, "forbidden_scope")
            raise HTTPException(403, "forbidden")
        return principal

    def _tenant_read(request: Request, tenant_id: str) -> dict[str, Any]:
        principal = _principal(request)
        if is_platform_principal(principal, billing):
            return principal
        if principal.get("kind") == "admin_key":
            _deny(request, principal, "forbidden_scope")
            raise HTTPException(403, "forbidden")
        try:
            billing.auth.require(principal, "billing.read")
        except BillingError as error:
            _deny(request, principal, "forbidden_scope")
            raise _err(error) from error
        own = principal.get("tenant_id") or billing.default_tenant_id()
        if tenant_id != own:
            _deny(request, principal, "cross_tenant_denied", tenant_id=own)
            raise HTTPException(404, "not found")
        return principal

    # ---- plans ---------------------------------------------------------
    @router.get("/plans")
    async def list_plans(
        request: Request, status: str | None = None, limit: int = Query(default=100, ge=1, le=200)
    ) -> dict[str, Any]:
        _platform(request)
        return {"plans": _call(lambda: governance.list_plans(status=status, limit=limit))}

    @router.post("/plans", status_code=201)
    async def create_plan(body: PlanCreateBody, request: Request) -> dict[str, Any]:
        principal = _platform(request)
        return _call(
            lambda: governance.create_plan(
                body.model_dump(), principal, client_ip=client_ip(request)
            )
        )

    @router.get("/plans/{plan_id}")
    async def get_plan(plan_id: str, request: Request) -> dict[str, Any]:
        _platform(request)
        return _call(lambda: governance.get_plan(plan_id))

    @router.patch("/plans/{plan_id}")
    async def update_plan(plan_id: str, body: PlanUpdateBody, request: Request) -> dict[str, Any]:
        principal = _platform(request)
        return _call(
            lambda: governance.update_plan(
                plan_id, body.model_dump(exclude_unset=True), principal,
                client_ip=client_ip(request),
            )
        )

    @router.post("/plans/{plan_id}/archive")
    async def archive_plan(plan_id: str, request: Request) -> dict[str, Any]:
        principal = _platform(request)
        return _call(
            lambda: governance.archive_plan(
                plan_id, principal, client_ip=client_ip(request)
            )
        )

    # ---- tenant plan ---------------------------------------------------
    @router.get("/tenants/{tenant_id}/plan")
    async def get_tenant_plan(tenant_id: str, request: Request) -> dict[str, Any]:
        _tenant_read(request, tenant_id)
        return _call(lambda: governance.current_plan(tenant_id))

    @router.put("/tenants/{tenant_id}/plan")
    async def put_tenant_plan(
        tenant_id: str, body: AssignmentBody, request: Request
    ) -> dict[str, Any]:
        principal = _platform(request)
        return _call(
            lambda: governance.assign_plan(
                tenant_id, body.plan_id, principal, reason=body.reason,
                client_ip=client_ip(request),
            )
        )

    @router.get("/tenants/{tenant_id}/plan/history")
    async def tenant_plan_history(
        tenant_id: str, request: Request, limit: int = Query(default=50, ge=1, le=200)
    ) -> dict[str, Any]:
        _tenant_read(request, tenant_id)
        return _call(lambda: governance.plan_history(tenant_id, limit=limit))

    # ---- usage ---------------------------------------------------------
    @router.get("/tenants/{tenant_id}/usage")
    async def tenant_usage(
        tenant_id: str, request: Request, period_id: str | None = None
    ) -> dict[str, Any]:
        _tenant_read(request, tenant_id)
        return _call(lambda: governance.usage(tenant_id, period_id=period_id))

    # ---- denials -------------------------------------------------------
    @router.get("/tenants/{tenant_id}/denials")
    async def tenant_denials(
        tenant_id: str, request: Request, category: str | None = None,
        date_from: str | None = Query(default=None, alias="from"),
        date_to: str | None = Query(default=None, alias="to"),
        limit: int = Query(default=100, ge=1, le=500),
    ) -> dict[str, Any]:
        _tenant_read(request, tenant_id)
        return _call(
            lambda: governance.denials(
                tenant_id, category=category, date_from=date_from, date_to=date_to, limit=limit
            )
        )

    # ---- platform audit / config --------------------------------------
    @router.get("/audit")
    async def governance_audit(
        request: Request, tenant_id: str | None = None,
        include_platform: bool = False, action: str | None = None,
        date_from: str | None = Query(default=None, alias="from"),
        date_to: str | None = Query(default=None, alias="to"),
        limit: int = Query(default=100, ge=1, le=500),
    ) -> dict[str, Any]:
        _platform(request)
        return {
            "audit": _call(
                lambda: governance.audit(
                    tenant_id=tenant_id, include_platform=include_platform,
                    action=action, date_from=date_from, date_to=date_to, limit=limit,
                )
            )
        }

    @router.get("/config")
    async def get_governance_config(request: Request) -> dict[str, Any]:
        _platform(request)
        return governance.config()

    @router.put("/config")
    async def put_governance_config(body: GovernanceConfigBody, request: Request) -> dict[str, Any]:
        principal = _platform(request)
        return _call(
            lambda: governance.update_config(
                body.model_dump(exclude_unset=True), principal, client_ip=client_ip(request)
            )
        )

    return router
