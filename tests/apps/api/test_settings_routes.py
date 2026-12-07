"""Settings HTTP contract (012 FR-004..FR-013, extended by 015)."""

from __future__ import annotations

from model_platform.app_settings import SETTINGS_SPEC

EXPECTED_COUNT = len(SETTINGS_SPEC)


async def test_get_returns_only_live_keys(settings_api) -> None:
    body = (await settings_api.client.get("/api/settings")).json()
    assert len(body["settings"]) == EXPECTED_COUNT
    assert "image_model" in body["settings"]
    assert "search_model" not in body["settings"]
    assert "colorblind" not in body["settings"]


async def test_patch_ignores_unknown_keys(settings_api) -> None:
    response = await settings_api.client.patch(
        "/api/settings",
        json={"settings": {"theme": "dark", "search_model": "chatty"}},
    )
    assert response.status_code == 200
    settings = response.json()["settings"]
    assert settings["theme"] == "dark"
    assert "search_model" not in settings


async def test_invalid_patch_is_rejected_without_partial_write(settings_api) -> None:
    response = await settings_api.client.patch(
        "/api/settings",
        json={"settings": {"theme": "dark", "day_start": "noon"}},
    )
    assert response.status_code == 400
    assert "day_start" in response.json()["detail"]
    current = (await settings_api.client.get("/api/settings")).json()["settings"]
    assert current["theme"] == "system"


async def test_export_contains_no_dead_keys(settings_api) -> None:
    body = (await settings_api.client.get("/api/settings/export")).json()
    assert len(body["settings"]) == EXPECTED_COUNT
    assert "tray_pace" not in body["settings"]


async def test_import_drops_unknown_keys_and_keeps_the_rest(settings_api) -> None:
    response = await settings_api.client.post(
        "/api/settings/import",
        json={"settings": {"theme": "dark", "search_model": "tavily", "day_start": 6}},
    )
    assert response.status_code == 200
    body = response.json()
    assert body["ignored"] == ["search_model"]
    assert body["settings"]["theme"] == "dark"
    assert body["settings"]["day_start"] == 6


async def test_import_type_error_writes_nothing(settings_api) -> None:
    await settings_api.client.post(
        "/api/settings/import", json={"settings": {"theme": "dark"}}
    )
    response = await settings_api.client.post(
        "/api/settings/import",
        json={"settings": {"theme": "light", "tray_refresh_minutes": "soon"}},
    )
    assert response.status_code == 400
    current = (await settings_api.client.get("/api/settings")).json()["settings"]
    assert current["theme"] == "dark"


async def test_reset_restores_defaults_without_touching_prices(settings_api) -> None:
    settings_api.store.set_model_price(
        "gpt-4o", input_per_mtok=2.0, output_per_mtok=10.0
    )
    await settings_api.client.patch("/api/settings", json={"settings": {"theme": "dark"}})

    response = await settings_api.client.post("/api/settings/reset")

    assert response.status_code == 200
    assert response.json()["settings"]["theme"] == "system"
    assert len(response.json()["settings"]) == EXPECTED_COUNT
    assert settings_api.store.get_model_price("gpt-4o") is not None
