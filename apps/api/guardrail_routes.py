"""AI guardrail HTTP API: policies, rules, template, provider, events, test and config (020)."""

from __future__ import annotations

import csv
import datetime
import io
import json
from typing import Any

from admin_auth import (
    client_ip,
    is_platform_principal,
    require_admin,
    resolve_admin_principal,
)
from billing_platform.auth import BillingError
from fastapi import APIRouter, HTTPException, Query, Request, Response
from guardrail_platform.errors import GuardrailError
from pydantic import BaseModel, ConfigDict


class PolicyBody(BaseModel):
    model_config = ConfigDict(extra="allow")
    name: Any = None
    description: Any = ""
    enabled: Any = False
    priority: Any = 100
    stage: Any = "both"
    scope_models: Any = None
    allowlist: Any = None
    stream_buffer_chars: Any = None
    fail_mode: Any = "fail_closed"
    use_external_provider: Any = True


class PolicyUpdateBody(BaseModel):
    model_config = ConfigDict(extra="allow")


class RuleBody(BaseModel):
    model_config = ConfigDict(extra="allow")
    name: Any = None
    category: Any = None
    match_type: Any = None
    action: Any = None
    stage: Any = "both"
    patterns: Any = None
    threshold: Any = None
    priority: Any = 100
    enabled: Any = True
    display_label: Any = None


class RuleUpdateBody(BaseModel):
    model_config = ConfigDict(extra="allow")


class TemplateBody(BaseModel):
    model_config = ConfigDict(extra="allow")


class ApplyTemplateBody(BaseModel):
    model_config = ConfigDict(extra="allow")
    enabled: bool = False


class ProviderBody(BaseModel):
    model_config = ConfigDict(extra="allow")


class TestBody(BaseModel):
    text: Any = None
    stage: str = "request"
    model: str | None = None
    use_provider: bool = False


class GuardrailConfigBody(BaseModel):
    model_config = ConfigDict(extra="allow")


EVENT_EXPORT_COLUMNS = (
    "id", "request_id", "tenant_id", "key_id", "model", "policy_id", "rule_id",
    "category", "action", "stage", "source", "result", "provider_name",
    "provider_latency_ms", "match_count", "error_code", "http_status", "created_at",
)


def create_guardrail_router(guardrail, billing=None, access_store=None) -> APIRouter:
    billing = billing or guardrail.billing
    access_store = access_store or getattr(billing, "access_store", None)
    router = APIRouter(prefix="/api/guardrails", tags=["guardrails"])

    def _err(error: GuardrailError | BillingError) -> HTTPException:
        detail = f"{error.code}: {error.detail}" if error.code else error.detail
        return HTTPException(error.status_code, detail)

    def _call(fn):
        try:
            return fn()
        except (GuardrailError, BillingError) as error:
            raise _err(error) from error

    def _principal(request: Request) -> dict[str, Any]:
        return resolve_admin_principal(billing, access_store, request, force_recheck=False)

    def _deny(request: Request, principal: dict[str, Any] | None, reason: str,
              tenant_id: str | None = None) -> None:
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

    def _tenant_scope(request: Request, tenant_id: str | None, *, manage: bool = False) -> tuple[dict[str, Any], str]:
        principal = _principal(request)
        if is_platform_principal(principal, billing):
            target = tenant_id or billing.default_tenant_id()
            _call(lambda: guardrail.policies._tenant_exists(target))
            return principal, target
        if principal.get("kind") == "admin_key":
            _deny(request, principal, "forbidden_scope")
            raise HTTPException(403, "forbidden")
        own = principal.get("tenant_id") or billing.default_tenant_id()
        if tenant_id and tenant_id != own:
            _deny(request, principal, "cross_tenant_denied", tenant_id=own)
            raise HTTPException(404, "not found")
        try:
            billing.auth.require(principal, "billing.read")
        except BillingError as error:
            _deny(request, principal, "forbidden_scope")
            raise _err(error) from error
        if manage and principal.get("role") not in {"owner", "admin"}:
            _deny(request, principal, "forbidden_scope", tenant_id=own)
            raise HTTPException(403, "forbidden")
        return principal, own

    # ---- policies ------------------------------------------------------
    @router.get("/policies")
    async def list_policies(request: Request, tenant_id: str | None = None) -> dict[str, Any]:
        _principal_row, target = _tenant_scope(request, tenant_id)
        return {"tenant_id": target, "policies": _call(lambda: guardrail.list_policies(target))}

    @router.post("/policies", status_code=201)
    async def create_policy(body: PolicyBody, request: Request, tenant_id: str | None = None) -> dict[str, Any]:
        principal, target = _tenant_scope(request, tenant_id, manage=True)
        return _call(
            lambda: guardrail.create_policy(
                target, body.model_dump(exclude_unset=True), principal, client_ip=client_ip(request)
            )
        )

    @router.get("/policies/{policy_id}")
    async def get_policy(policy_id: str, request: Request, tenant_id: str | None = None) -> dict[str, Any]:
        _principal_row, target = _tenant_scope(request, tenant_id)
        return _call(lambda: guardrail.get_policy(policy_id, target))

    @router.patch("/policies/{policy_id}")
    async def update_policy(
        policy_id: str, body: PolicyUpdateBody, request: Request, tenant_id: str | None = None
    ) -> dict[str, Any]:
        principal, target = _tenant_scope(request, tenant_id, manage=True)
        return _call(
            lambda: guardrail.update_policy(
                policy_id, target, body.model_dump(exclude_unset=True), principal,
                client_ip=client_ip(request),
            )
        )

    @router.delete("/policies/{policy_id}")
    async def delete_policy(policy_id: str, request: Request, tenant_id: str | None = None) -> dict[str, Any]:
        principal, target = _tenant_scope(request, tenant_id, manage=True)
        return _call(
            lambda: guardrail.delete_policy(policy_id, target, principal, client_ip=client_ip(request))
        )

    # ---- rules ---------------------------------------------------------
    @router.get("/policies/{policy_id}/rules")
    async def list_rules(policy_id: str, request: Request, tenant_id: str | None = None) -> dict[str, Any]:
        _principal_row, target = _tenant_scope(request, tenant_id)
        return {"policy_id": policy_id, "rules": _call(lambda: guardrail.list_rules(policy_id, target))}

    @router.post("/policies/{policy_id}/rules", status_code=201)
    async def create_rule(
        policy_id: str, body: RuleBody, request: Request, tenant_id: str | None = None
    ) -> dict[str, Any]:
        principal, target = _tenant_scope(request, tenant_id, manage=True)
        return _call(
            lambda: guardrail.create_rule(
                policy_id, target, body.model_dump(exclude_unset=True), principal,
                client_ip=client_ip(request),
            )
        )

    def _rule_scope(rule_id: str, request: Request, *, manage: bool) -> tuple[dict[str, Any], str]:
        row = _call(lambda: guardrail.policies.get_rule(rule_id))
        if not row.get("tenant_id"):
            raise GuardrailError("guardrail_rule_not_found", "guardrail rule not found", status_code=404)
        principal, target = _tenant_scope(request, row["tenant_id"], manage=manage)
        return principal, target

    @router.patch("/rules/{rule_id}")
    async def update_rule(rule_id: str, body: RuleUpdateBody, request: Request) -> dict[str, Any]:
        principal, target = _rule_scope(rule_id, request, manage=True)
        return _call(
            lambda: guardrail.update_rule(
                rule_id, target, body.model_dump(exclude_unset=True), principal,
                client_ip=client_ip(request),
            )
        )

    @router.delete("/rules/{rule_id}")
    async def delete_rule(rule_id: str, request: Request) -> dict[str, Any]:
        principal, target = _rule_scope(rule_id, request, manage=True)
        return _call(
            lambda: guardrail.delete_rule(rule_id, target, principal, client_ip=client_ip(request))
        )

    # ---- platform template ---------------------------------------------
    @router.get("/template")
    async def get_template(request: Request) -> dict[str, Any]:
        _platform(request)
        return {"template": _call(lambda: guardrail.get_template())}

    @router.put("/template")
    async def put_template(body: TemplateBody, request: Request) -> dict[str, Any]:
        principal = _platform(request)
        return {"template": _call(
            lambda: guardrail.replace_template(
                body.model_dump(), principal, client_ip=client_ip(request)
            )
        )}

    @router.delete("/template")
    async def delete_template(request: Request) -> dict[str, Any]:
        principal = _platform(request)
        return _call(lambda: guardrail.delete_template(principal, client_ip=client_ip(request)))

    @router.post("/tenants/{tenant_id}/apply-template", status_code=201)
    async def apply_template(tenant_id: str, body: ApplyTemplateBody, request: Request) -> dict[str, Any]:
        principal = _platform(request)
        return _call(
            lambda: guardrail.apply_template(
                tenant_id, enabled=body.enabled, actor=principal, client_ip=client_ip(request)
            )
        )

    # ---- provider ------------------------------------------------------
    @router.get("/provider")
    async def get_provider(request: Request, tenant_id: str | None = None) -> dict[str, Any]:
        _principal_row, target = _tenant_scope(request, tenant_id)
        return _call(lambda: guardrail.get_provider(target))

    @router.put("/provider")
    async def put_provider(
        body: ProviderBody, request: Request, tenant_id: str | None = None
    ) -> dict[str, Any]:
        principal, target = _tenant_scope(request, tenant_id, manage=True)
        return _call(
            lambda: guardrail.upsert_provider(
                target, body.model_dump(exclude_unset=True), principal, client_ip=client_ip(request)
            )
        )

    @router.delete("/provider")
    async def delete_provider(request: Request, tenant_id: str | None = None) -> dict[str, Any]:
        principal, target = _tenant_scope(request, tenant_id, manage=True)
        return _call(
            lambda: guardrail.delete_provider(target, principal, client_ip=client_ip(request))
        )

    # ---- test ----------------------------------------------------------
    @router.post("/test")
    async def test_guardrail(body: TestBody, request: Request, tenant_id: str | None = None) -> dict[str, Any]:
        _principal_row, target = _tenant_scope(request, tenant_id, manage=True)
        return await _call_async(
            lambda: guardrail.test_evaluate(
                target, body.text, stage=body.stage, model=body.model, use_provider=body.use_provider
            )
        )

    async def _call_async(fn):
        try:
            return await fn()
        except (GuardrailError, BillingError) as error:
            raise _err(error) from error

    # ---- events --------------------------------------------------------
    @router.get("/events")
    async def list_events(
        request: Request, tenant_id: str | None = None, category: str | None = None,
        action: str | None = None, stage: str | None = None, model: str | None = None,
        date_from: str | None = Query(default=None, alias="from"),
        date_to: str | None = Query(default=None, alias="to"),
        limit: int = Query(default=100, ge=1, le=500),
    ) -> dict[str, Any]:
        _principal_row, target = _tenant_scope(request, tenant_id)
        return _call(
            lambda: guardrail.query_events(
                target, category=category, action=action, stage=stage, model=model,
                date_from=date_from, date_to=date_to, limit=limit,
            )
        )

    @router.get("/events/export")
    async def export_events(
        request: Request, format: str = "csv", tenant_id: str | None = None,
        category: str | None = None, action: str | None = None, stage: str | None = None,
        model: str | None = None,
        date_from: str | None = Query(default=None, alias="from"),
        date_to: str | None = Query(default=None, alias="to"),
    ) -> Response:
        if format not in {"csv", "json"}:
            raise HTTPException(400, "invalid_guardrail_filter: format must be csv or json")
        _principal_row, target = _tenant_scope(request, tenant_id)
        events = _call(
            lambda: guardrail.export_events(
                target, category=category, action=action, stage=stage, model=model,
                date_from=date_from, date_to=date_to,
            )
        )
        stamp = datetime.datetime.now(datetime.UTC).strftime("%Y%m%d%H%M%S")
        if format == "json":
            payload = {
                "events": events, "exported_at": datetime.datetime.now(datetime.UTC).replace(microsecond=0).isoformat(),
                "filter": {"tenant_id": target, "from": date_from, "to": date_to,
                           "category": category, "action": action, "stage": stage, "model": model},
            }
            return Response(
                content=json.dumps(payload, ensure_ascii=False, indent=2),
                media_type="application/json",
                headers={"Content-Disposition": f'attachment; filename="opentalos-guardrails-{stamp}.json"'},
            )
        buffer = io.StringIO()
        writer = csv.writer(buffer)
        writer.writerow(EVENT_EXPORT_COLUMNS)
        for event in events:
            writer.writerow(["" if event.get(column) is None else event.get(column) for column in EVENT_EXPORT_COLUMNS])
        return Response(
            content="\ufeff" + buffer.getvalue(),
            media_type="text/csv; charset=utf-8",
            headers={"Content-Disposition": f'attachment; filename="opentalos-guardrails-{stamp}.csv"'},
        )

    # ---- platform config ----------------------------------------------
    @router.get("/config")
    async def get_config(request: Request) -> dict[str, Any]:
        _platform(request)
        return guardrail.config()

    @router.put("/config")
    async def put_config(body: GuardrailConfigBody, request: Request) -> dict[str, Any]:
        principal = _platform(request)
        return _call(
            lambda: guardrail.update_config(
                body.model_dump(exclude_unset=True), principal, client_ip=client_ip(request)
            )
        )

    return router
