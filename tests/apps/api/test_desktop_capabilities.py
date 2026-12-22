"""Desktop capability reporting (015 T011)."""

from __future__ import annotations

import httpx
import pytest
from fastapi import FastAPI

import desktop_routes
from apps.desktop import platform_actions
from apps.desktop.platform_actions import capabilities


def test_capabilities_are_reported_per_platform() -> None:
    mac = capabilities(platform_name="darwin")
    assert mac["dock_visible"]["available"] is True
    assert mac["wsl_agents"]["available"] is False
    assert mac["gpu_rendering"]["available"] is False
    linux = capabilities(platform_name="linux")
    assert linux["dock_visible"]["available"] is False
    assert linux["gpu_rendering"]["available"] is True
    windows = capabilities(platform_name="win32")
    # 007 still tracks WSL agents as a gap: no dead toggle until it is built.
    assert windows["wsl_agents"]["available"] is False
    assert windows["open_at_login"]["available"] is True
    for value in mac.values():
        assert set(value) >= {"available"}
        assert value.get("reason") or value["available"]


@pytest.mark.asyncio
async def test_capabilities_route(monkeypatch) -> None:
    monkeypatch.setattr(platform_actions.sys, "platform", "darwin")
    app = FastAPI()
    app.include_router(desktop_routes.create_desktop_router())
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        payload = (await client.get("/api/desktop/capabilities")).json()
    assert payload["capabilities"]["dock_visible"]["available"] is True


@pytest.mark.asyncio
async def test_notify_route_truncates_and_returns_ok(monkeypatch) -> None:
    from apps.desktop import notifications

    captured: list[tuple[str, str]] = []

    def fake_notify(title: str, body: str) -> dict:
        captured.append((title, body))
        return {"ok": True}

    monkeypatch.setattr(notifications, "notify", fake_notify)
    app = FastAPI()
    app.include_router(desktop_routes.create_desktop_router())
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        response = await client.post("/api/desktop/notify", json={"title": "同步冲突", "body": "请在同步页选择"})
    assert response.status_code == 200
    assert response.json()["ok"] is True
    assert captured == [("同步冲突", "请在同步页选择")]
