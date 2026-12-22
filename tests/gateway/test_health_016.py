"""Gateway /healthz contract (016 US5 T036)."""

from __future__ import annotations

from pathlib import Path

import httpx
import pytest

from apps.gateway.main import create_app
from gateway.service import GatewayService
from model_platform.control_plane import ControlPlaneStore
from model_platform.discovery import ModelDescriptor


class OkUpstream:
    async def complete(self, resolved, payload):
        raise AssertionError("not used")

    async def stream(self, resolved, payload):
        raise AssertionError("not used")


@pytest.fixture
async def health_client(tmp_path: Path, monkeypatch) -> httpx.AsyncClient:
    store = ControlPlaneStore(tmp_path / "gateway.db")
    account = store.create_account(
        provider="openai", name="Primary", backend="openai-compatible",
        base_url="https://example.test/v1", api_key="secret",
    )
    store.replace_models(
        account["id"],
        [ModelDescriptor("gpt-4o", "GPT-4o", "openai-chat", 128000, True, False, "provider")],
    )
    monkeypatch.setenv("OPENTALOS_DB_PATH", str(tmp_path / "gateway.db"))
    service = GatewayService(store, upstreams={"openai-compatible": OkUpstream()})
    app = create_app(service)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
        yield client


async def test_healthz_shape_and_scrubbed_last_error(health_client) -> None:
    response = await health_client.get("/healthz")
    assert response.status_code == 200
    payload = response.json()
    assert payload["status"] == "ok"
    assert set(payload) >= {"status", "version", "components", "service_mode", "last_error"}
    assert payload["components"]["gateway"] == "ok"
    assert payload["last_error"] is None

    from gateway.request_log import GatewayRequestLog

    log = GatewayRequestLog(Path(health_client._transport.app.state.gateway.store.path))
    started = log.start(model_requested="m", stream=False, client="t")
    log.finish(
        started["id"],
        status="error",
        error="https://user:pass@proxy.test token=abc " + "x" * 500,
        failure_class="all_candidates_failed",
    )
    payload = (await health_client.get("/healthz")).json()
    assert payload["last_error"] is not None
    assert len(payload["last_error"]) <= 200
    assert "pass" not in payload["last_error"] and "abc" not in payload["last_error"]
