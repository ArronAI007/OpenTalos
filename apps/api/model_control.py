"""HTTP routes for provider accounts, model discovery, and control-plane profiles."""

from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, HTTPException
from fastapi.responses import PlainTextResponse
from pydantic import BaseModel, ConfigDict, Field, model_validator

from model_platform.control_plane import (
    ControlPlaneStore,
    ControlPlaneValidationError,
)
from model_platform.discovery import ModelDiscovery
from model_platform.presets import list_presets
from gateway.request_log import GatewayRequestLog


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


class CreateRoutingGroupBody(BaseModel):
    name: str = Field(min_length=1)
    mode: Literal["order", "rotate", "usage", "smart", "pace", "weight"]
    members: list[RoutingMemberBody] = Field(min_length=1)
    sticky: bool = True
    intent_model: str | None = None


class UpdateRoutingGroupBody(BaseModel):
    mode: Literal["order", "rotate", "usage", "smart", "pace", "weight"] | None = None
    members: list[RoutingMemberBody] | None = None
    sticky: bool | None = None
    intent_model: str | None = None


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


class PriceCurrencyBody(BaseModel):
    currency: str = Field(min_length=3, max_length=3)


class SetDefaultModelBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    account_id: str = Field(min_length=1)
    model_id: str = Field(min_length=1)


def create_model_control_router(
    store: ControlPlaneStore,
    discovery: ModelDiscovery | None = None,
) -> APIRouter:
    router = APIRouter(prefix="/api/model-control", tags=["model-control"])
    model_discovery = discovery or ModelDiscovery()
    usage_log = GatewayRequestLog(store.path)

    @router.get("/presets")
    async def presets() -> dict:
        return {"presets": [preset.to_dict() for preset in list_presets()]}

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

    @router.get("/default-models")
    async def list_default_models() -> dict:
        return {"defaults": store.list_default_models()}

    @router.put("/default-models/{purpose}")
    async def set_default_model(
        purpose: Literal["chat", "embedding"],
        body: SetDefaultModelBody,
    ) -> dict:
        try:
            store.set_default_model(
                purpose,
                account_id=body.account_id,
                model_id=body.model_id,
            )
        except ControlPlaneValidationError as error:
            raise HTTPException(400, str(error)) from error
        return {"defaults": store.list_default_models()}

    @router.delete("/default-models/{purpose}")
    async def clear_default_model(
        purpose: Literal["chat", "embedding"],
    ) -> dict:
        try:
            store.clear_default_model(purpose)
        except ControlPlaneValidationError as error:
            raise HTTPException(400, str(error)) from error
        return {"defaults": store.list_default_models()}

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
    async def create_routing_group(body: CreateRoutingGroupBody) -> dict:
        return store.create_routing_group(
            name=body.name,
            mode=body.mode,
            members=[member.model_dump() for member in body.members],
            sticky=body.sticky,
            intent_model=body.intent_model,
        )

    @router.patch("/routing-groups/{group_id}")
    async def update_routing_group(
        group_id: str,
        body: UpdateRoutingGroupBody,
    ) -> dict:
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
        )
        if group is None:
            raise HTTPException(404, "routing group not found")
        return group

    @router.delete("/routing-groups/{group_id}", status_code=204)
    async def delete_routing_group(group_id: str) -> None:
        if not store.delete_routing_group(group_id):
            raise HTTPException(404, "routing group not found")

    @router.get("/quotas")
    async def list_quotas(account_id: str | None = None) -> dict:
        return {"quotas": store.latest_quota_snapshots(account_id)}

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

    @router.get("/usage.csv", response_class=PlainTextResponse)
    async def usage_csv(
        start: str | None = None,
        end: str | None = None,
        provider: str | None = None,
        account_name: str | None = None,
        client_name: str | None = None,
    ) -> PlainTextResponse:
        return PlainTextResponse(
            usage_log.export_csv(
                start=start,
                end=end,
                provider=provider,
                account_name=account_name,
                client_name=client_name,
            ),
            media_type="text/csv",
            headers={"Content-Disposition": 'attachment; filename="opentalos-usage.csv"'},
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
        return price

    @router.delete("/prices", status_code=204)
    async def delete_price(model_id: str) -> None:
        if not store.delete_model_price(model_id):
            raise HTTPException(404, "model price not found")

    @router.put("/prices/currency")
    async def save_price_currency(body: PriceCurrencyBody) -> dict:
        try:
            return {"currency": store.set_price_currency(body.currency)}
        except ControlPlaneValidationError as error:
            raise HTTPException(400, str(error)) from error

    @router.get("/usage")
    async def usage() -> dict:
        summary = usage_log.usage_summary()
        summary["currency"] = store.get_price_currency()
        return summary

    return router
