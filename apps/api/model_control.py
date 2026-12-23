"""HTTP routes for provider accounts, model discovery, and control-plane profiles."""

from __future__ import annotations

import asyncio
import datetime
from typing import Any, Literal
from urllib.parse import urlparse

from admin_auth import is_platform_principal, resolve_admin_principal
from agent_platform.session_metadata import cached_session_metadata
from agent_platform.session_usage import SessionUsageScanner
from billing_platform.auth import BillingError
from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.responses import StreamingResponse
from gateway.request_log import GatewayRequestLog
from model_platform.app_settings import AppSettingsStore
from model_platform.control_plane import (
    ControlPlaneConflictError,
    ControlPlaneStore,
    ControlPlaneValidationError,
)
from model_platform.discovery import ModelDiscovery
from model_platform.importers import preview_import
from model_platform.otlp import export_usage_otlp
from model_platform.presets import list_presets
from model_platform.quota_readers import ProviderQuotaReader
from model_platform.usage_alerts import check_usage_alerts
from pydantic import BaseModel, ConfigDict, Field, model_validator


class ImportPreviewBody(BaseModel):
    source: str
    content: str = Field(min_length=1)


class CreateAccountBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    provider: str = Field(min_length=1)
    name: str = Field(min_length=1)
    backend: str = Field(min_length=1)
    base_url: str | None = None
    api_key: str = Field(min_length=1)
    proxy_url: str | None = None


class UpdateAccountBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str | None = Field(default=None, min_length=1)
    base_url: str | None = None
    api_key: str | None = Field(default=None, min_length=1)
    proxy_url: str | None = None
    enabled: bool | None = None

    @model_validator(mode="after")
    def require_change(self):
        if not self.model_fields_set:
            raise ValueError("at least one field is required")
        return self


class SaveProfileBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1)
    payload: dict


class RoutingMemberBody(BaseModel):
    target: str = Field(min_length=1)
    weight: float = Field(default=1, gt=0)


RoutingPreference = Literal["none", "free", "cheapest", "fastest"]


class CreateRoutingGroupBody(BaseModel):
    name: str = Field(min_length=1)
    mode: Literal["order", "rotate", "usage", "smart", "pace", "weight"]
    members: list[RoutingMemberBody] = Field(min_length=1)
    sticky: bool = True
    intent_model: str | None = None
    preference: RoutingPreference = "none"
    purpose: Literal["chat", "embedding"] = "chat"


class UpdateRoutingGroupBody(BaseModel):
    mode: Literal["order", "rotate", "usage", "smart", "pace", "weight"] | None = None
    members: list[RoutingMemberBody] | None = None
    sticky: bool | None = None
    intent_model: str | None = None
    preference: RoutingPreference | None = None
    purpose: Literal["chat", "embedding"] | None = None


class CreateModelBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    model_id: str = Field(min_length=1, max_length=200)
    display_name: str | None = Field(default=None, min_length=1, max_length=200)
    purpose: Literal["chat", "embedding"] = "chat"


class UpdateModelBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    purpose: Literal["chat", "embedding"] | None = None
    display_name: str | None = Field(default=None, min_length=1, max_length=200)

    @model_validator(mode="after")
    def require_change(self):
        if not self.model_fields_set:
            raise ValueError("at least one field is required")
        return self


class EmbeddingConfigBody(BaseModel):
    model_config = ConfigDict(extra="allow")

    max_inputs: Any = None
    max_chars_per_input: Any = None
    max_total_chars: Any = None


class RoutingIntentBody(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    keywords: str = Field(min_length=1, max_length=500)
    target: str = Field(min_length=1, max_length=300)


class QuotaSnapshotBody(BaseModel):
    account_id: str = Field(min_length=1)
    window_name: str = Field(min_length=1)
    remaining: float = Field(ge=0)
    limit_value: float = Field(gt=0)
    unit: str = Field(min_length=1)
    reset_at: str | None = None


class ModelPriceBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    model_id: str = Field(min_length=1)
    input_per_mtok: float = Field(ge=0)
    output_per_mtok: float = Field(ge=0)
    cached_per_mtok: float | None = Field(default=None, ge=0)
    reasoning_per_mtok: float | None = Field(default=None, ge=0)


class OtlpSettingsBody(BaseModel):
    enabled: bool | None = None
    endpoint: str | None = None
    headers_json: str | None = None
    batch_size: int | None = Field(default=None, ge=1, le=1000)


class OtlpExportBody(BaseModel):
    since: str | None = None


class AlertSettingsBody(BaseModel):
    enabled: bool | None = None
    daily_cost: float | None = Field(default=None, ge=0)
    daily_tokens: int | None = Field(default=None, ge=0)
    quota_percent: float | None = Field(default=None, ge=0, le=100)
    webhook_url: str | None = None
    channels_json: str | None = None
    reset_reminder: bool | None = None
    task_done_reminder: bool | None = None
    balance_threshold: float | None = Field(default=None, ge=0)
    reset_hours: int | None = Field(default=None, ge=1, le=168)
    task_done_delay_minutes: int | None = Field(default=None, ge=0, le=1440)


class QuotaRefreshBody(BaseModel):
    account_id: str | None = None


class PriceCurrencyBody(BaseModel):
    currency: str = Field(min_length=3, max_length=3)


class SetDefaultModelBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    account_id: str = Field(min_length=1)
    model_id: str = Field(min_length=1)


def create_model_control_router(
    store: ControlPlaneStore,
    discovery: ModelDiscovery | None = None,
    *,
    billing=None,
    access_store=None,
) -> APIRouter:
    router = APIRouter(prefix="/api/model-control", tags=["model-control"])
    model_discovery = discovery or ModelDiscovery()
    usage_log = GatewayRequestLog(store.path)

    def _audit(action: str, details: dict[str, Any], principal: dict[str, Any] | None = None,
               *, target_type: str | None = None, target_id: str | None = None) -> None:
        if billing is None:
            return
        principal = principal or {}
        try:
            billing.store.audit(
                None,
                principal.get("member_id"),
                action,
                details,
                actor_type=principal.get("actor_type") or "admin",
                actor_label=principal.get("actor_label") or principal.get("username"),
                target_type=target_type,
                target_id=target_id,
            )
        except Exception:  # noqa: BLE001, S110
            pass

    def _platform(request: Request) -> dict[str, Any]:
        if billing is None:
            return {"local": True, "actor_type": "local", "actor_label": "local"}
        try:
            principal = resolve_admin_principal(
                billing, access_store, request, force_recheck=False
            )
        except BillingError as error:
            raise HTTPException(error.status_code, error.detail) from error
        if not is_platform_principal(principal, billing):
            _audit(
                "admin.denied", {"reason": "forbidden_scope"},
                principal, target_type="model_control",
            )
            raise HTTPException(403, "forbidden")
        return principal

    @router.get("/presets")
    async def presets() -> dict:
        return {"presets": [preset.to_dict() for preset in list_presets()]}

    @router.post("/import/preview")
    async def import_preview(body: ImportPreviewBody) -> dict:
        try:
            items = preview_import(body.source, body.content)
        except (ValueError, OSError) as error:
            raise HTTPException(400, str(error)) from error
        return {
            "providers": [
                {
                    **item,
                    "api_key": item["api_key"][:4] + "****" if item["api_key"] else "",
                }
                for item in items
            ],
            "count": len(items),
        }

    @router.post("/import/apply", status_code=201)
    async def import_apply(body: ImportPreviewBody) -> dict:
        try:
            items = preview_import(body.source, body.content)
        except (ValueError, OSError) as error:
            raise HTTPException(400, str(error)) from error
        created = []
        skipped = []
        for item in items:
            if not item.get("api_key"):
                skipped.append({"name": item["name"], "reason": "missing API key"})
                continue
            try:
                created.append(
                    store.create_account(
                        provider=item["provider"],
                        name=item["name"],
                        backend=item["backend"],
                        api_key=item["api_key"],
                        base_url=item["base_url"],
                    )
                )
            except ControlPlaneValidationError as error:
                skipped.append({"name": item["name"], "reason": str(error)})
        return {"created": created, "skipped": skipped}

    @router.get("/accounts/health")
    async def account_health() -> dict:
        return {"accounts": usage_log.account_health()}

    @router.get("/accounts")
    async def list_accounts() -> dict:
        return {"accounts": store.list_accounts()}

    @router.post("/accounts", status_code=201)
    async def create_account(body: CreateAccountBody) -> dict:
        try:
            return store.create_account(**body.model_dump())
        except ControlPlaneValidationError as error:
            raise HTTPException(400, str(error)) from error

    @router.patch("/accounts/{account_id}")
    async def update_account(account_id: str, body: UpdateAccountBody) -> dict:
        try:
            account = store.update_account(
                account_id,
                **body.model_dump(exclude_unset=True),
            )
        except ControlPlaneValidationError as error:
            raise HTTPException(400, str(error)) from error
        if account is None:
            raise HTTPException(404, "account not found")
        return account

    @router.delete("/accounts/{account_id}", status_code=204)
    async def delete_account(account_id: str) -> None:
        if not store.delete_account(account_id):
            raise HTTPException(404, "account not found")

    @router.post("/accounts/{account_id}/discover")
    async def discover_models(account_id: str) -> dict:
        account = store.get_account_secret(account_id)
        if account is None:
            raise HTTPException(404, "account not found")
        try:
            descriptors = await model_discovery.discover(account)
        except RuntimeError as error:
            raise HTTPException(502, str(error)) from error
        return {"models": store.replace_models(account_id, descriptors)}

    @router.get("/models")
    async def list_models(account_id: str | None = None, q: str | None = None) -> dict:
        return {"models": store.list_models(account_id=account_id, query=q)}

    @router.post("/accounts/{account_id}/models", status_code=201)
    async def create_model(account_id: str, body: CreateModelBody, request: Request) -> dict:
        principal = _platform(request)
        try:
            model = store.add_model(
                account_id,
                model_id=body.model_id,
                purpose=body.purpose,
                display_name=body.display_name,
            )
        except ControlPlaneConflictError as error:
            raise HTTPException(409, str(error)) from error
        except ControlPlaneValidationError as error:
            raise HTTPException(400, str(error)) from error
        _audit("embedding.model.added", {
            "account_id": account_id, "model_id": model["model_id"],
            "purpose": model["purpose"], "protocol": model["protocol"],
        }, principal, target_type="model", target_id=model["id"])
        return model

    @router.patch("/models/{model_row_id}")
    async def update_model(model_row_id: str, body: UpdateModelBody, request: Request) -> dict:
        principal = _platform(request)
        try:
            model = store.update_model(
                model_row_id,
                purpose=body.purpose,
                display_name=body.display_name,
            )
        except ControlPlaneValidationError as error:
            raise HTTPException(400, str(error)) from error
        if model is None:
            raise HTTPException(404, "model not found")
        _audit("embedding.model.updated", {
            "model_id": model["model_id"], "account_id": model["account_id"],
            "purpose": model["purpose"], "protocol": model["protocol"],
        }, principal, target_type="model", target_id=model["id"])
        return model

    @router.get("/default-models")
    async def list_default_models() -> dict:
        return {"defaults": store.list_default_models()}

    @router.put("/default-models/{purpose}")
    async def set_default_model(
        purpose: Literal["chat", "embedding"],
        body: SetDefaultModelBody,
        request: Request,
    ) -> dict:
        principal = _platform(request)
        try:
            store.set_default_model(
                purpose,
                account_id=body.account_id,
                model_id=body.model_id,
            )
        except ControlPlaneValidationError as error:
            raise HTTPException(400, str(error)) from error
        if purpose == "embedding":
            _audit("embedding.default.updated", {
                "action": "set", "account_id": body.account_id, "model_id": body.model_id,
            }, principal, target_type="default_model", target_id="embedding")
        return {"defaults": store.list_default_models()}

    @router.delete("/default-models/{purpose}")
    async def clear_default_model(
        purpose: Literal["chat", "embedding"],
        request: Request,
    ) -> dict:
        principal = _platform(request)
        try:
            store.clear_default_model(purpose)
        except ControlPlaneValidationError as error:
            raise HTTPException(400, str(error)) from error
        if purpose == "embedding":
            _audit("embedding.default.updated", {"action": "clear"}, principal,
                   target_type="default_model", target_id="embedding")
        return {"defaults": store.list_default_models()}

    @router.get("/embedding-config")
    async def get_embedding_config(request: Request) -> dict:
        _platform(request)
        return store.get_embedding_config()

    @router.put("/embedding-config")
    async def update_embedding_config(body: EmbeddingConfigBody, request: Request) -> dict:
        principal = _platform(request)
        try:
            updated = store.update_embedding_config(
                body.model_dump(exclude_unset=True)
            )
        except ControlPlaneValidationError as error:
            raise HTTPException(400, str(error)) from error
        _audit("embedding.config.updated", {"config": updated}, principal,
               target_type="embedding_config")
        return updated

    @router.post("/imports/legacy")
    async def import_legacy() -> dict:
        return {"imported": store.import_legacy_configs(store.list_legacy_configs())}

    @router.get("/profiles")
    async def list_profiles() -> dict:
        return {"profiles": store.list_profiles()}

    @router.post("/profiles", status_code=201)
    async def save_profile(body: SaveProfileBody) -> dict:
        try:
            return store.save_profile(body.name, body.payload)
        except ControlPlaneValidationError as error:
            raise HTTPException(400, str(error)) from error

    @router.delete("/profiles/{profile_id}", status_code=204)
    async def delete_profile(profile_id: str) -> None:
        if not store.delete_profile(profile_id):
            raise HTTPException(404, "profile not found")

    @router.get("/routing-groups")
    async def list_routing_groups() -> dict:
        return {"groups": store.list_routing_groups()}

    @router.post("/routing-groups", status_code=201)
    async def create_routing_group(body: CreateRoutingGroupBody, request: Request) -> dict:
        principal = _platform(request)
        try:
            group = store.create_routing_group(
                name=body.name,
                mode=body.mode,
                members=[member.model_dump() for member in body.members],
                sticky=body.sticky,
                intent_model=body.intent_model,
                preference=body.preference,
                purpose=body.purpose,
            )
        except ControlPlaneValidationError as error:
            raise HTTPException(400, str(error)) from error
        _audit("embedding.routing_group.created", {
            "name": group["name"], "purpose": group["purpose"],
            "mode": group["mode"], "members": len(group["members"]),
        }, principal, target_type="routing_group", target_id=group["id"])
        return group

    @router.patch("/routing-groups/{group_id}")
    async def update_routing_group(
        group_id: str,
        body: UpdateRoutingGroupBody,
        request: Request,
    ) -> dict:
        principal = _platform(request)
        try:
            group = store.update_routing_group(
                group_id,
                mode=body.mode,
                members=(
                    [member.model_dump() for member in body.members]
                    if body.members is not None
                    else None
                ),
                sticky=body.sticky,
                intent_model=body.intent_model,
                preference=body.preference,
                purpose=body.purpose,
            )
        except ControlPlaneValidationError as error:
            raise HTTPException(400, str(error)) from error
        if group is None:
            raise HTTPException(404, "routing group not found")
        _audit("embedding.routing_group.updated", {
            "name": group["name"], "purpose": group["purpose"],
            "mode": group["mode"], "members": len(group["members"]),
        }, principal, target_type="routing_group", target_id=group["id"])
        return group

    @router.post("/routing-groups/{group_id}/intents")
    async def add_routing_intent(group_id: str, body: RoutingIntentBody, request: Request) -> dict:
        _platform(request)
        try:
            group = store.add_routing_intent(
                group_id, name=body.name, keywords=body.keywords, target=body.target
            )
        except ControlPlaneValidationError as error:
            raise HTTPException(400, str(error)) from error
        if group is None:
            raise HTTPException(404, "routing group not found")
        return group

    @router.delete("/routing-groups/{group_id}/intents/{intent_id}")
    async def delete_routing_intent(group_id: str, intent_id: str, request: Request) -> dict:
        _platform(request)
        group = store.delete_routing_intent(group_id, intent_id)
        if group is None:
            raise HTTPException(404, "routing group not found")
        return group

    @router.delete("/routing-groups/{group_id}", status_code=204)
    async def delete_routing_group(group_id: str, request: Request) -> None:
        principal = _platform(request)
        if not store.delete_routing_group(group_id):
            raise HTTPException(404, "routing group not found")
        _audit("embedding.routing_group.deleted", {"group_id": group_id}, principal,
               target_type="routing_group", target_id=group_id)

    @router.get("/quotas")
    async def list_quotas(account_id: str | None = None) -> dict:
        return {"quotas": store.latest_quota_snapshots(account_id)}

    @router.post("/quotas/refresh")
    async def refresh_quotas(body: QuotaRefreshBody | None = None) -> dict:
        reader = ProviderQuotaReader(
            default_proxy=AppSettingsStore(store).effective_proxy()
        )
        accounts = store.list_accounts()
        if body and body.account_id:
            accounts = [item for item in accounts if item["id"] == body.account_id]
        results = []
        for account in accounts:
            secret = store.get_account_secret(account["id"])
            if secret is None or not secret.get("enabled"):
                continue
            item = {
                "account_id": account["id"],
                "account_name": account["name"],
                "provider": account["provider"],
                "readings": 0,
                "error": None,
            }
            try:
                readings = await reader.read(secret)
                for reading in readings:
                    store.record_quota_snapshot(
                        account["id"],
                        window_name=reading.window_name,
                        remaining=reading.remaining,
                        limit_value=reading.limit_value,
                        unit=reading.unit,
                        reset_at=reading.reset_at,
                    )
                item["readings"] = len(readings)
            except Exception as error:  # noqa: BLE001 - provider errors must not break the page
                item["error"] = str(error)
            results.append(item)
        return {"results": results}

    @router.get("/quotas/history")
    async def quota_history(
        account_id: str | None = None,
        window_name: str | None = None,
        limit: int = 200,
    ) -> dict:
        return {
            "quotas": store.list_quota_history(
                account_id=account_id,
                window_name=window_name,
                limit=limit,
            )
        }

    @router.post("/quotas", status_code=201)
    async def record_quota(body: QuotaSnapshotBody) -> dict:
        try:
            return store.record_quota_snapshot(
                body.account_id,
                window_name=body.window_name,
                remaining=body.remaining,
                limit_value=body.limit_value,
                unit=body.unit,
                reset_at=body.reset_at,
            )
        except ControlPlaneValidationError as error:
            raise HTTPException(400, str(error)) from error

    @router.get("/otlp/settings")
    async def otlp_settings() -> dict:
        return {"settings": store.get_otlp_settings()}

    @router.put("/otlp/settings")
    async def update_otlp_settings(body: OtlpSettingsBody) -> dict:
        if body.endpoint:
            parsed = urlparse(body.endpoint)
            if parsed.scheme not in {"http", "https"} or not parsed.netloc:
                raise HTTPException(400, "endpoint must be an http(s) URL")
        if body.headers_json:
            try:
                import json

                json.loads(body.headers_json)
            except ValueError as error:
                raise HTTPException(400, "headers_json must be valid JSON") from error
        return {
            "settings": store.update_otlp_settings(
                **body.model_dump(exclude_unset=True)
            )
        }

    @router.post("/otlp/export")
    async def otlp_export(body: OtlpExportBody | None = None) -> dict:
        try:
            return await export_usage_otlp(
                store,
                usage_log,
                since=body.since if body else None,
            )
        except ValueError as error:
            raise HTTPException(400, str(error)) from error

    @router.get("/alerts/settings")
    async def alert_settings() -> dict:
        return {"settings": store.get_alert_settings()}

    @router.put("/alerts/settings")
    async def update_alert_settings(body: AlertSettingsBody) -> dict:
        if body.webhook_url:
            parsed = urlparse(body.webhook_url)
            if parsed.scheme not in {"http", "https"} or not parsed.netloc:
                raise HTTPException(400, "webhook_url must be an http(s) URL")
        if body.channels_json:
            try:
                import json

                channels = json.loads(body.channels_json)
                if not isinstance(channels, dict):
                    raise TypeError("channels_json must be an object")
            except (ValueError, TypeError) as error:
                raise HTTPException(400, "channels_json must be a JSON object") from error
        return {
            "settings": store.update_alert_settings(
                **body.model_dump(exclude_unset=True)
            )
        }

    @router.get("/alerts")
    async def list_alerts(limit: int = 50) -> dict:
        return {"alerts": store.list_usage_alerts(limit=limit)}

    @router.post("/alerts/check")
    async def check_alerts() -> dict:
        created = await check_usage_alerts(store, usage_log)
        return {"created": created, "alerts": store.list_usage_alerts(limit=50)}

    @router.post("/alerts/{alert_id}/ack")
    async def acknowledge_alert(alert_id: str) -> dict:
        if not store.acknowledge_usage_alert(alert_id):
            raise HTTPException(404, "alert not found or already acknowledged")
        return {"ok": True}

    @router.post("/usage/scan-sessions")
    async def scan_session_usage() -> dict:
        rows = await asyncio.to_thread(SessionUsageScanner().scan)
        created = await asyncio.to_thread(usage_log.import_session_usage, rows)
        return {"scanned": len(rows), "created": created, "total": usage_log.query_requests(limit=1)["total"]}

    @router.get("/usage/context")
    async def usage_context(
        start: str | None = None,
        end: str | None = None,
        provider: str | None = None,
    ) -> dict:
        rows = usage_log.context_usage(start=start, end=end, provider=provider)
        metadata = cached_session_metadata() or []
        agents: list[dict] = []
        for row in rows:
            agent = row["agent"]
            cache_total = int(row["input_tokens"]) + int(row["cached_tokens"])
            related = [
                item for item in metadata
                if item.get("agent") == agent
                and (not start or str(item.get("updated_at") or "") >= start)
            ]
            compactions = sum(int(item.get("compactions") or 0) for item in related)
            thresholds = [
                token
                for item in related
                for token in (item.get("compaction_tokens") or [])
            ]
            agents.append(
                {
                    "agent": agent,
                    "requests": int(row["requests"]),
                    "avg_context": int(row["avg_context"]),
                    "max_context": int(row["max_context"]),
                    "cached_tokens": int(row["cached_tokens"]),
                    "cache_hit_rate": (
                        int(row["cached_tokens"]) / cache_total * 100
                        if cache_total
                        else 0
                    ),
                    "cost_usd": float(row["cost_usd"] or 0),
                    "compactions": compactions,
                    "compaction_threshold": (
                        int(sum(thresholds) / len(thresholds)) if thresholds else None
                    ),
                }
            )
        summary = usage_log.usage_summary()
        return {
            "agents": agents,
            "gateway_contexts": summary.get("contexts", []),
            "prompts_available": False,
        }

    @router.get("/usage/sessions")
    async def usage_sessions(
        start: str | None = None,
        end: str | None = None,
        agent: str | None = None,
        model: str | None = None,
        project: str | None = None,
        provider: str | None = None,
        search: str | None = None,
        limit: int = Query(50, ge=1, le=500),
        offset: int = Query(0, ge=0),
    ) -> dict:
        raw = usage_log.session_usage_report(start=start, end=end, model=model, provider=provider)
        # Never scan inline: a cold metadata cache must not block the tab.
        # The background warmup/loop fills it; until then report metadata_ready=false.
        metadata = cached_session_metadata() or []
        meta_by_id: dict[str, dict] = {}
        for item in metadata:
            meta_by_id.setdefault(item["session_id"], item)

        def total(row: dict) -> int:
            return int(row["input_tokens"]) + int(row["output_tokens"])

        sessions: dict[str, dict] = {}
        for row in raw["session_rows"]:
            sid = row["session_id"]
            item = sessions.setdefault(
                sid,
                {
                    "session_id": sid,
                    "id": f"{row['agent']}:{sid}",
                    "agent": row["agent"],
                    "models": set(),
                    "model_tokens": {},
                    "model_costs": {},
                    "account_name": row["account_name"],
                    "requests": 0,
                    "input_tokens": 0,
                    "output_tokens": 0,
                    "cached_tokens": 0,
                    "cache_write_tokens": 0,
                    "reasoning_tokens": 0,
                    "cost_usd": 0.0,
                    "duration_ms": 0,
                    "started_at": row["started_at"],
                    "finished_at": row["finished_at"],
                },
            )
            model_name = row["model_resolved"] or "unknown"
            item["models"].add(model_name)
            item["model_tokens"][model_name] = item["model_tokens"].get(model_name, 0) + total(row)
            item["model_costs"][model_name] = item["model_costs"].get(model_name, 0.0) + float(row["cost_usd"] or 0)
            item["requests"] += int(row["requests"])
            item["input_tokens"] += int(row["input_tokens"])
            item["output_tokens"] += int(row["output_tokens"])
            item["cached_tokens"] += int(row["cached_tokens"])
            item["cache_write_tokens"] += int(row["cache_write_tokens"])
            item["reasoning_tokens"] += int(row["reasoning_tokens"])
            item["cost_usd"] += float(row["cost_usd"] or 0)
            item["duration_ms"] += int(row["duration_ms"] or 0)
            item["started_at"] = min(item["started_at"], row["started_at"])
            item["finished_at"] = max(item["finished_at"], row["finished_at"])

        all_agents = sorted({item["agent"] for item in sessions.values()})
        all_models = sorted({m for item in sessions.values() for m in item["models"]})
        all_projects = sorted({(meta_by_id.get(item["session_id"]) or {}).get("project") or "未分组" for item in sessions.values()})
        needle = (search or "").strip().lower()

        def matches(item: dict) -> bool:
            meta = meta_by_id.get(item["session_id"]) or {}
            title = str(meta.get("title") or "")
            proj = str(meta.get("project") or "未分组")
            if agent and item["agent"].lower() != agent.lower() and str(meta.get("source") or "").lower() != agent.lower():
                return False
            if model and model not in item["models"]:
                return False
            if project and proj != project:
                return False
            return not (
                needle
                and needle not in f"{title} {item['session_id']} {proj} {' '.join(item['models'])}".lower()
            )

        active_map = {
            (row["session_id"], row["client_name"]): float(row["active_seconds"] or 0)
            for row in raw.get("session_active", [])
        }
        allowed = {sid: item for sid, item in sessions.items() if matches(item)}
        allowed_ids = set(allowed)
        for item in allowed.values():
            meta = meta_by_id.get(item["session_id"]) or {}
            item["title"] = meta.get("title") or f"会话 {item['session_id'][:8]}"
            item["project"] = meta.get("project") or "未分组"
            item["source"] = meta.get("source") or item["agent"].lower()
            item["user_messages"] = int(meta.get("user_messages") or 0)
            item["assistant_messages"] = int(meta.get("assistant_messages") or 0)
            item["messages"] = int(meta.get("messages") or 0)
            item["tool_calls"] = int(meta.get("tool_calls") or 0)
            item["cwd"] = meta.get("cwd") or ""
            item["file"] = meta.get("file") or ""
            item["size_bytes"] = int(meta.get("size_bytes") or 0)
            item["tokens"] = total(item)
            # No usage in the log at all: expose null so the UI shows "unknown"
            # and medians/p90 skip it instead of averaging in fake zeros.
            item["tokens_missing"] = item["tokens"] == 0
            if item["tokens_missing"]:
                item["tokens"] = None
            item["active_seconds"] = round(
                active_map.get(
                    (item["session_id"], item["agent"]),
                    item["duration_ms"] / 1000,
                )
            )

        daily_map: dict[str, dict] = {}
        hourly_map: dict[tuple[str, int], dict] = {}
        for row in raw.get("session_daily", []):
            if row["session_id"] not in allowed_ids:
                continue
            day = row["day"]
            item = daily_map.setdefault(day, {"day": day, "requests": 0, "sessions": set(), "input_tokens": 0, "output_tokens": 0, "cached_tokens": 0, "cache_write_tokens": 0, "cost_usd": 0.0, "duration_ms": 0})
            item["requests"] += int(row["requests"])
            item["sessions"].add(row["session_id"])
            for key in ("input_tokens", "output_tokens", "cached_tokens", "cache_write_tokens", "duration_ms"):
                item[key] += int(row[key])
            item["cost_usd"] += float(row["cost_usd"] or 0)
        for row in raw.get("session_hourly", []):
            if row["session_id"] not in allowed_ids:
                continue
            key = (str(row["weekday"]), int(row["hour"]))
            item = hourly_map.setdefault(key, {"weekday": key[0], "hour": key[1], "requests": 0, "sessions": set(), "tokens": 0})
            item["requests"] += int(row["requests"])
            item["sessions"].add(row["session_id"])
            item["tokens"] += int(row["total_tokens"])
        daily = []
        for item in sorted(daily_map.values(), key=lambda value: value["day"]):
            daily.append(
                {
                    **item,
                    "sessions": len(item["sessions"]),
                    "tokens": item["input_tokens"] + item["output_tokens"],
                    "total_tokens": item["input_tokens"]
                    + item["output_tokens"]
                    + item["cached_tokens"]
                    + item["cache_write_tokens"],
                }
            )
        hourly = [{**item, "sessions": len(item["sessions"])} for item in hourly_map.values()]

        model_map: dict[str, dict] = {}
        project_map: dict[str, dict] = {}
        skill_map: dict[str, dict] = {}
        tool_map: dict[str, dict] = {}
        tool_week_map: dict[tuple[str, str], int] = {}
        for item in allowed.values():
            meta = meta_by_id.get(item["session_id"]) or {}
            for name, model_tokens in item["model_tokens"].items():
                value = model_map.setdefault(name, {"model": name, "sessions": 0, "requests": 0, "tokens": 0, "cost_usd": 0.0})
                value["sessions"] += 1
                value["tokens"] += int(model_tokens)
                value["cost_usd"] += item["cost_usd"] * (
                    int(model_tokens) / item["tokens"] if item["tokens"] else 0
                )
            proj = item["project"]
            value = project_map.setdefault(proj, {"project": proj, "sessions": 0, "tokens": 0, "cost_usd": 0.0})
            value["sessions"] += 1
            value["tokens"] += int(item["tokens"] or 0)
            value["cost_usd"] += item["cost_usd"]
            for skill, calls in (meta.get("skills") or {}).items():
                value = skill_map.setdefault(skill, {"name": skill, "calls": 0, "sessions": 0, "last_used": "", "agents": set(), "projects": set()})
                value["calls"] += int(calls)
                value["sessions"] += 1
                value["last_used"] = max(value["last_used"], item["finished_at"])
                value["agents"].add(item["agent"])
                value["projects"].add(proj)
            for tool, calls in (meta.get("tools") or {}).items():
                value = tool_map.setdefault(tool, {"name": tool, "calls": 0, "sessions": 0})
                value["calls"] += int(calls)
                value["sessions"] += 1
            for raw_key, calls in (meta.get("tool_days") or {}).items():
                tool, day = raw_key.split("|", 1)
                try:
                    date = datetime.date.fromisoformat(day)
                except ValueError:
                    continue
                week = (date - datetime.timedelta(days=date.weekday())).isoformat()
                tool_week_map[(week, tool)] = tool_week_map.get((week, tool), 0) + int(calls)

        session_rows = sorted(
            allowed.values(), key=lambda item: item["tokens"] or 0, reverse=True
        )
        summary_tokens = sum(int(item["tokens"] or 0) for item in session_rows)
        summary_cost = sum(item["cost_usd"] for item in session_rows)
        summary_input = sum(item["input_tokens"] for item in session_rows)
        summary_output = sum(item["output_tokens"] for item in session_rows)
        summary_cached = sum(item["cached_tokens"] for item in session_rows)
        summary_cache_write = sum(item["cache_write_tokens"] for item in session_rows)
        active_seconds = sum(item["active_seconds"] for item in session_rows)
        unpriced_requests = sum(
            int(row.get("unpriced_requests") or 0) for row in raw["session_rows"]
        )
        unpriced = sum(1 for item in model_map.values() if item["tokens"] > 0 and item["cost_usd"] == 0)
        shape_buckets = [(1, 5), (6, 15), (16, 30), (31, 60), (61, 120), (121, None)]
        shape = []
        for low, high in shape_buckets:
            count = sum(1 for item in session_rows if item["messages"] >= low and (high is None or item["messages"] <= high))
            shape.append({"label": f"{low}+" if high is None else f"{low}–{high}", "sessions": count})
        tool_total = sum(item["calls"] for item in tool_map.values())
        tools = sorted(tool_map.values(), key=lambda item: item["calls"], reverse=True)
        for item in tools:
            item["share"] = item["calls"] / tool_total * 100 if tool_total else 0
        skills = sorted(skill_map.values(), key=lambda item: item["calls"], reverse=True)
        for item in skills:
            item["agents"] = sorted(item["agents"])
            item["projects"] = sorted(item["projects"])
        return {
            "summary": {
                "sessions": len(session_rows),
                "tokens": summary_tokens,
                "input_tokens": summary_input,
                "output_tokens": summary_output,
                "cached_tokens": summary_cached,
                "cache_write_tokens": summary_cache_write,
                "total_tokens": summary_tokens + summary_cached + summary_cache_write,
                "cost_usd": summary_cost,
                "active_seconds": active_seconds,
                "projects": len(project_map),
                "unpriced_models": unpriced,
                "unpriced_requests": unpriced_requests,
            },
            "metadata_ready": bool(metadata),
            "filters": {"agents": all_agents, "models": all_models, "projects": all_projects},
            "daily": daily,
            "hourly": hourly,
            "models": sorted(model_map.values(), key=lambda item: item["tokens"], reverse=True),
            "projects": sorted(project_map.values(), key=lambda item: item["tokens"], reverse=True),
            "sessions": session_rows[offset: offset + limit],
            "total": len(session_rows),
            "shape": shape,
            "skills": skills,
            "tools": tools,
            "tool_series": [
                {"week": week, "tool": tool, "calls": calls}
                for (week, tool), calls in sorted(tool_week_map.items())
            ],
        }

    @router.get("/usage/report")
    async def usage_report(
        request: Request,
        start: str | None = None,
        end: str | None = None,
        status: str | None = None,
        search: str | None = None,
        agent: str | None = None,
        model: str | None = None,
        provider: str | None = None,
        protocol: str | None = None,
        tenant_id: str | None = None,
        key_id: str | None = None,
        timezone: str | None = None,
    ) -> dict:
        _platform(request)
        selected = timezone
        if selected is None:
            selected = str(AppSettingsStore(store).get().get("timezone") or "") or None
        if selected:
            from model_platform.timezone_buckets import validate_timezone

            try:
                validate_timezone(selected)
            except Exception as error:
                raise HTTPException(400, "timezone must be an IANA zone") from error
        return usage_log.usage_report(
            start=start, end=end, status=status, search=search, agent=agent,
            model=model, provider=provider, protocol=protocol, tenant_id=tenant_id,
            key_id=key_id, timezone=selected,
        )

    @router.get("/usage/requests")
    async def usage_requests(
        request: Request,
        start: str | None = None,
        end: str | None = None,
        status: str | None = None,
        search: str | None = None,
        agent: str | None = None,
        model: str | None = None,
        provider: str | None = None,
        protocol: str | None = None,
        tenant_id: str | None = None,
        key_id: str | None = None,
        sort: str | None = None,
        order: str = "desc",
        limit: int = Query(100, ge=1, le=500),
        offset: int = Query(0, ge=0),
    ) -> dict:
        _platform(request)
        return usage_log.query_requests(
            start=start,
            end=end,
            status=status,
            search=search,
            agent=agent,
            model=model,
            provider=provider,
            protocol=protocol,
            tenant_id=tenant_id,
            key_id=key_id,
            sort=sort,
            order=order,
            limit=limit,
            offset=offset,
        )

    @router.get("/usage.csv")
    async def usage_csv(
        request: Request,
        start: str | None = None,
        end: str | None = None,
        status: str | None = None,
        search: str | None = None,
        agent: str | None = None,
        model: str | None = None,
        provider: str | None = None,
        account_name: str | None = None,
        client_name: str | None = None,
        protocol: str | None = None,
        tenant_id: str | None = None,
        key_id: str | None = None,
    ) -> StreamingResponse:
        _platform(request)
        filters = {
            "start": start,
            "end": end,
            "status": status,
            "search": search,
            "agent": agent,
            "model": model,
            "provider": provider,
            "account_name": account_name,
            "client_name": client_name,
            "protocol": protocol,
            "tenant_id": tenant_id,
            "key_id": key_id,
        }
        headers = {"Content-Disposition": 'attachment; filename="opentalos-usage.csv"'}
        if await asyncio.to_thread(usage_log.count_export_rows, **filters) >= 500_000:
            # Row cap reached: the file is a newest-first snapshot, not the full set.
            headers["X-Truncated"] = "1"
        return StreamingResponse(
            usage_log.export_csv_chunks(**filters),
            media_type="text/csv",
            headers=headers,
        )

    @router.get("/prices")
    async def list_prices() -> dict:
        return {
            "prices": store.list_model_prices(),
            "currency": store.get_price_currency(),
        }

    @router.put("/prices")
    async def save_price(body: ModelPriceBody) -> dict:
        try:
            price = store.set_model_price(
                body.model_id,
                input_per_mtok=body.input_per_mtok,
                output_per_mtok=body.output_per_mtok,
                cached_per_mtok=body.cached_per_mtok,
                reasoning_per_mtok=body.reasoning_per_mtok,
            )
        except ControlPlaneValidationError as error:
            raise HTTPException(400, str(error)) from error
        usage_log.reprice_usage(
            {item["model_id"]: item for item in store.list_model_prices()},
            store.get_price_currency(),
            force=True,
        )
        return price

    @router.delete("/prices", status_code=204)
    async def delete_price(model_id: str) -> None:
        if not store.delete_model_price(model_id):
            raise HTTPException(404, "model price not found")
        usage_log.reprice_usage(
            {item["model_id"]: item for item in store.list_model_prices()},
            store.get_price_currency(),
            force=True,
        )

    @router.put("/prices/currency")
    async def save_price_currency(body: PriceCurrencyBody) -> dict:
        try:
            currency = store.set_price_currency(body.currency)
        except ControlPlaneValidationError as error:
            raise HTTPException(400, str(error)) from error
        usage_log.reprice_usage(
            {item["model_id"]: item for item in store.list_model_prices()},
            currency,
            force=True,
        )
        return {"currency": currency}

    @router.get("/usage")
    async def usage() -> dict:
        summary = usage_log.usage_summary()
        summary["currency"] = store.get_price_currency()
        return summary

    return router
