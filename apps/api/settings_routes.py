"""HTTP routes for persistent application settings."""

from __future__ import annotations

import time
from typing import Any
from urllib.parse import urlparse

import httpx
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from apps.desktop.platform_actions import capabilities
from model_platform.app_settings import AppSettingsStore, unknown_keys
from model_platform.control_plane import ControlPlaneStore, ControlPlaneValidationError
from sync_platform.store import CREDENTIAL_NAMES, SyncCredentialStore


class SettingsPatch(BaseModel):
    settings: dict[str, Any]


class SettingsImport(BaseModel):
    settings: dict[str, Any]


class SecretBody(BaseModel):
    name: str
    value: str


class ProxyTestBody(BaseModel):
    proxy: str | None = None
    kind: str = "global"
    url: str = Field(default="https://example.com", min_length=1)


def create_settings_router(store: ControlPlaneStore) -> APIRouter:
    router = APIRouter(prefix="/api/settings", tags=["settings"])
    settings = AppSettingsStore(store)
    credentials = SyncCredentialStore(store.path)

    def secret_flags() -> dict[str, bool]:
        presence = credentials.presence()
        return {f"{name}_set": present for name, present in presence.items()}

    def save(patch: dict[str, Any]) -> dict:
        try:
            return {"settings": settings.update(patch)}
        except ControlPlaneValidationError as error:
            raise HTTPException(400, str(error)) from error

    @router.get("")
    async def get_settings() -> dict:
        return {
            "settings": settings.get(),
            "quick_panel_shortcut_status": settings.shortcut_status(),
            "capabilities": capabilities(),
            **secret_flags(),
        }

    @router.post("/secrets")
    async def set_secret(body: SecretBody) -> dict:
        if body.name not in CREDENTIAL_NAMES:
            raise HTTPException(400, "unknown credential name")
        credentials.set(body.name, body.value)
        return {"ok": True, "set": credentials.presence()}

    @router.patch("")
    async def update_settings(body: SettingsPatch) -> dict:
        return save(body.settings)

    @router.post("/reset")
    async def reset_settings() -> dict:
        return {"settings": settings.reset()}

    @router.get("/export")
    async def export_settings() -> dict:
        return {
            "schema": "opentalos-app-settings-v1",
            "settings": settings.get(),
        }

    @router.post("/import")
    async def import_settings(body: SettingsImport) -> dict:
        ignored = unknown_keys(body.settings)
        try:
            replaced = settings.replace(body.settings)
        except ControlPlaneValidationError as error:
            raise HTTPException(400, str(error)) from error
        return {
            "ok": True,
            "applied": len(replaced),
            "ignored": ignored,
            "settings": replaced,
        }

    @router.post("/proxy-test")
    async def proxy_test(body: ProxyTestBody) -> dict:
        target = body.url.strip()
        parsed = urlparse(target)
        if parsed.scheme not in {"http", "https"} or not parsed.netloc:
            raise HTTPException(400, "url must be an http(s) URL")
        if body.kind not in {"global", "update"}:
            raise HTTPException(400, "proxy_kind_unavailable")
        from model_platform.proxy_policy import proxy_for

        proxy = (
            body.proxy
            if body.proxy is not None
            else proxy_for(body.kind, settings.get())  # type: ignore[arg-type]
        ) or None
        if proxy == "direct":
            proxy = None
        if proxy:
            checked = urlparse(proxy)
            if checked.scheme not in {"http", "https", "socks5"} or not checked.netloc:
                raise HTTPException(400, "proxy must be an http(s)/socks5 URL")
        started = time.perf_counter()
        kwargs: dict[str, Any] = {"timeout": 8, "trust_env": False}
        if proxy:
            kwargs["proxy"] = proxy
        try:
            async with httpx.AsyncClient(**kwargs) as client:
                response = await client.get(target)
            return {
                "ok": response.status_code < 500,
                "status": response.status_code,
                "latency_ms": round((time.perf_counter() - started) * 1000),
                "proxy": proxy or "direct",
            }
        except Exception as error:  # connectivity failures are expected here
            return {
                "ok": False,
                "status": None,
                "latency_ms": round((time.perf_counter() - started) * 1000),
                "proxy": proxy or "direct",
                "error": str(error),
            }

    return router
