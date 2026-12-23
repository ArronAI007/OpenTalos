"""Gateway model catalog purpose exposure tests (021 T017)."""

from __future__ import annotations

from pathlib import Path

import httpx
from gateway.service import GatewayService
from gateway_access.store import GatewayAccessStore
from model_platform.control_plane import ControlPlaneStore
from model_platform.discovery import ModelDescriptor

from apps.gateway.main import create_app


async def test_v1_models_includes_purpose_without_breaking_fields(tmp_path: Path, monkeypatch) -> None:
    db = tmp_path / "chat.db"
    monkeypatch.setenv("OPENTALOS_DB_PATH", str(db))
    store = ControlPlaneStore(db)
    account = store.create_account(
        provider="openai", name="Primary", backend="openai-compatible",
        base_url="https://example.test/v1", api_key="secret",
    )
    store.replace_models(account["id"], [
        ModelDescriptor("text-embedding-3-small", "Embedding", "openai-embedding", None,
                        False, False, "provider", purpose="embedding"),
        ModelDescriptor("gpt-4o", "Chat", "openai-chat", 128000, True, False, "provider"),
    ])
    service = GatewayService(store)
    models = {item["protocol"]: item for item in service.models()}
    assert models["openai-embedding"]["purpose"] == "embedding"
    assert models["openai-chat"]["purpose"] == "chat"
    app = create_app(service, access_store=GatewayAccessStore(db))
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
        response = await client.get("/v1/models", headers={"Authorization": "Bearer opentalos-local"})
    assert response.status_code == 200
    data = {item["protocol"]: item for item in response.json()["data"]}
    assert data["openai-embedding"]["purpose"] == "embedding"
    assert data["openai-embedding"]["object"] == "model"
    assert data["openai-chat"]["owned_by"] == "openai"
