"""Read-only desktop capability API for the settings UI (015 T012)."""

from __future__ import annotations

from fastapi import APIRouter

from apps.desktop.platform_actions import capabilities


def create_desktop_router() -> APIRouter:
    router = APIRouter(prefix="/api/desktop", tags=["desktop"])

    @router.get("/capabilities")
    async def desktop_capabilities() -> dict:
        return {"capabilities": capabilities()}

    return router
