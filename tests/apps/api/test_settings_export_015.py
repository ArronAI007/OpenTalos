"""Settings API additions for 015 (T007/T008)."""

from __future__ import annotations

import json

import httpx
import pytest
from fastapi import FastAPI

from model_platform.control_plane import ControlPlaneStore
from model_platform.app_settings import AppSettingsStore
from settings_routes import create_settings_router


@pytest.fixture
async def api(tmp_path):
    db = tmp_path / "chat.db"
    store = ControlPlaneStore(db)
    app = FastAPI()
    app.include_router(create_settings_router(store))
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        yield client, db


async def test_get_includes_new_keys_status_and_capabilities(api) -> None:
    client, _ = api
    payload = (await client.get("/api/settings")).json()
    settings = payload["settings"]
    assert settings["sync_provider"] == "none"
    assert settings["tray_windows"] == "usage"
    assert payload["quick_panel_shortcut_status"] == "unset"
    assert "open_at_login" in payload["capabilities"]
    assert "available" in payload["capabilities"]["open_at_login"]


async def test_invalid_patch_is_atomic(api) -> None:
    client, _ = api
    response = await client.patch(
        "/api/settings", json={"settings": {"tray_windows": "usage,nope", "tray_click": "window"}}
    )
    assert response.status_code == 400
    current = (await client.get("/api/settings")).json()["settings"]
    assert current["tray_click"] == "panel"


async def test_export_has_no_secret_or_readonly_fields(api) -> None:
    client, _ = api
    await client.post("/api/settings/secrets", json={"name": "sync_github_token", "value": "ghp_x"})
    exported = (await client.get("/api/settings/export")).json()["settings"]
    assert "quick_panel_shortcut_status" not in exported
    assert not any("token" in key or "password" in key for key in exported)


async def test_secrets_are_stored_but_never_echoed(api) -> None:
    client, _ = api
    response = await client.post(
        "/api/settings/secrets", json={"name": "sync_passphrase", "value": "hunter2"}
    )
    assert response.status_code == 200
    body = response.json()
    assert body["set"]["sync_passphrase"] is True
    assert "hunter2" not in json.dumps(body)
    listing = (await client.get("/api/settings")).json()
    assert listing["sync_passphrase_set"] is True
    assert "hunter2" not in json.dumps(listing)


async def test_import_ignores_readonly_and_secret_fields(api) -> None:
    client, _ = api
    response = await client.post(
        "/api/settings/import",
        json={
            "settings": {
                "tray_click": "window",
                "quick_panel_shortcut_status": "ok",
                "sync_github_token": "leak",
            }
        },
    )
    assert response.status_code == 200
    applied = response.json()["settings"]
    assert applied["tray_click"] == "window"
    assert "sync_github_token" not in applied
    assert "quick_panel_shortcut_status" not in applied


async def test_settings_survive_a_reopened_store(api) -> None:
    client, db = api
    await client.patch("/api/settings", json={"settings": {"timezone": "Asia/Tokyo"}})
    reopened = AppSettingsStore(ControlPlaneStore(db))
    assert reopened.get()["timezone"] == "Asia/Tokyo"


async def test_unknown_secret_name_is_rejected(api) -> None:
    client, _ = api
    response = await client.post("/api/settings/secrets", json={"name": "nope", "value": "x"})
    assert response.status_code == 400
