"""Open-terminal endpoint (015 T034)."""

from __future__ import annotations

import httpx
import pytest
from fastapi import FastAPI

import desktop_routes
from model_platform.app_settings import AppSettingsStore
from model_platform.control_plane import ControlPlaneStore


@pytest.fixture
async def api(tmp_path):
    store = ControlPlaneStore(tmp_path / "chat.db")
    spawns: list[list[str]] = []
    AppSettingsStore(store).update({"session_terminal": "custom", "session_terminal_command": "kitty"})
    app = FastAPI()
    app.include_router(desktop_routes.create_desktop_router(store, spawn=spawns.append))
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        yield client, spawns


async def test_opens_configured_terminal(api, tmp_path) -> None:
    client, spawns = api
    target = tmp_path / "session dir"
    target.mkdir()
    response = await client.post("/api/desktop/open-terminal", json={"path": str(target)})
    assert response.status_code == 200
    assert spawns == [["kitty", str(target)]]


async def test_rejects_relative_or_missing_paths(api) -> None:
    client, spawns = api
    assert (await client.post("/api/desktop/open-terminal", json={"path": "relative"})).status_code == 400
    assert (
        await client.post("/api/desktop/open-terminal", json={"path": "/definitely/missing/dir"})
    ).status_code == 400
    assert spawns == []
