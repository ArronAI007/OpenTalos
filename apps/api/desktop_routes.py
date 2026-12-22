"""Desktop capability and terminal API for the settings UI (015 T012/T034)."""

from __future__ import annotations

import subprocess
from pathlib import Path

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from apps.desktop import notifications
from apps.desktop.platform_actions import capabilities, terminal_command
from model_platform.app_settings import AppSettingsStore
from model_platform.control_plane import ControlPlaneStore


class OpenTerminalBody(BaseModel):
    path: str = Field(min_length=1)


class NotifyBody(BaseModel):
    title: str = ""
    body: str = Field(min_length=1)


def create_desktop_router(
    store: ControlPlaneStore | None = None, *, spawn=None
) -> APIRouter:
    router = APIRouter(prefix="/api/desktop", tags=["desktop"])

    @router.get("/capabilities")
    async def desktop_capabilities() -> dict:
        return {"capabilities": capabilities()}

    @router.post("/open-terminal")
    async def open_terminal(body: OpenTerminalBody) -> dict:
        target = Path(body.path).expanduser()
        if not target.is_absolute() or not target.is_dir():
            raise HTTPException(400, "path must be an existing absolute directory")
        settings = AppSettingsStore(store).get() if store is not None else {}
        try:
            command = terminal_command(str(target), settings)
        except ValueError as error:
            raise HTTPException(400, str(error)) from error
        runner = spawn or subprocess.Popen
        try:
            runner(command)
        except Exception as error:  # noqa: BLE001 - terminal may be missing
            raise HTTPException(503, f"cannot open terminal: {error}") from error
        return {"ok": True, "command": command}

    @router.post("/notify")
    async def desktop_notify(body: NotifyBody) -> dict:
        return notifications.notify(body.title, body.body)

    return router
