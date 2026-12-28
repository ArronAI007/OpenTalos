"""HTTP control plane for local privacy masking and Gateway sharing config."""

from __future__ import annotations

from typing import Any, Literal

from fastapi import APIRouter, HTTPException, Query, Request
from pydantic import BaseModel, ConfigDict, Field

from gateway_access.store import GatewayAccessStore
from privacy.engine import PrivacyBlockedError, PrivacyEngine, PrivacyUnavailableError
from privacy.store import PrivacyRule, PrivacyStore


class PrivacySettingsBody(BaseModel):
    enabled: bool | None = None
    fail_closed: bool | None = None
    placeholder_ttl_seconds: int | None = Field(default=None, ge=1)
    never_mask: list[str] | None = Field(default=None, max_length=100)


class PrivacyRuleBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str = Field(pattern=r"^[a-z][a-z0-9_]{1,63}$")
    title: str = Field(min_length=1)
    pattern: str = Field(min_length=1)
    action: Literal["mask", "warn", "block"] = "mask"
    category: str = "custom"


class PrivacyTestBody(BaseModel):
    text: str
    scope: str = "test"


class SharingConfigBody(BaseModel):
    enabled: bool | None = None
    bind_host: str | None = None
    port: int | None = Field(default=None, ge=1, le=65535)
    exposure_warning_acknowledged: bool | None = None
    tls_mode: Literal["off", "custom", "mtls"] | None = None
    cert_file: str | None = None
    key_file: str | None = None
    ca_file: str | None = None
    require_client_cert: bool | None = None


def create_m7_router(
    *,
    privacy_store: PrivacyStore,
    privacy_engine: PrivacyEngine,
    access_store: GatewayAccessStore,
) -> APIRouter:
    router = APIRouter(prefix="/api/m7", tags=["m7"])

    @router.get("/privacy/settings")
    async def privacy_settings() -> dict:
        return privacy_store.get_settings()

    @router.patch("/privacy/settings")
    async def update_privacy_settings(body: PrivacySettingsBody) -> dict:
        try:
            return privacy_store.update_settings(**body.model_dump(exclude_unset=True))
        except ValueError as error:
            raise HTTPException(400, str(error)) from error

    @router.get("/privacy/rules")
    async def privacy_rules() -> dict:
        return {"rules": [rule.__dict__ for rule in privacy_store.list_rules()]}

    @router.post("/privacy/rules", status_code=201)
    async def save_privacy_rule(body: PrivacyRuleBody) -> dict:
        try:
            rule = privacy_store.save_rule(
                PrivacyRule(
                    id=body.id,
                    title=body.title,
                    pattern=body.pattern,
                    action=body.action,
                    category=body.category,
                )
            )
        except ValueError as error:
            raise HTTPException(400, str(error)) from error
        return rule.__dict__

    @router.delete("/privacy/rules/{rule_id}", status_code=204)
    async def delete_privacy_rule(rule_id: str) -> None:
        try:
            deleted = privacy_store.delete_rule(rule_id)
        except ValueError as error:
            raise HTTPException(400, str(error)) from error
        if not deleted:
            raise HTTPException(404, "privacy rule not found")

    @router.post("/privacy/test")
    async def test_privacy(body: PrivacyTestBody) -> dict:
        try:
            result = privacy_engine.mask_text(body.text, scope=body.scope)
        except PrivacyBlockedError as error:
            raise HTTPException(error.status_code, str(error)) from error
        except PrivacyUnavailableError as error:
            raise HTTPException(error.status_code, str(error)) from error
        return {
            "text": result.text,
            "matches": result.matches,
            "warnings": result.warnings,
        }

    @router.get("/privacy/requests")
    async def privacy_requests(limit: int = Query(50, ge=1, le=200)) -> dict:
        return {"requests": privacy_store.masking_requests(limit)}

    @router.get("/privacy/audit")
    async def privacy_audit(limit: int = Query(100, ge=1, le=500)) -> dict:
        return {"audit": privacy_store.list_audit(limit)}

    @router.get("/sharing/config")
    async def sharing_config() -> dict:
        return access_store.get_sharing()

    @router.put("/sharing/config")
    async def update_sharing_config(body: SharingConfigBody) -> dict:
        try:
            return access_store.update_sharing(**body.model_dump(exclude_unset=True))
        except ValueError as error:
            raise HTTPException(400, str(error)) from error

    return router
