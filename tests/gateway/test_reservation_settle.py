import sqlite3
from pathlib import Path

import httpx
import pytest

from apps.gateway.main import create_app
from gateway.service import GatewayService
from gateway_access.store import GatewayAccessStore
from model_platform.control_plane import ControlPlaneStore
from model_platform.discovery import ModelDescriptor


class _ExplodingUpstream:
    async def complete(self, resolved, payload):
        raise RuntimeError("upstream exploded unexpectedly")

    async def stream(self, resolved, payload):
        raise RuntimeError("upstream exploded unexpectedly")


@pytest.fixture
async def gateway_with_failing_upstream(tmp_path: Path):
    database = tmp_path / "gateway.db"
    control = ControlPlaneStore(database)
    account = control.create_account(
        provider="mock",
        name="Local",
        backend="mock",
        api_key="local",
    )
    control.replace_models(
        account["id"],
        [
            ModelDescriptor(
                "mock-model",
                "Mock",
                "openai-chat",
                32000,
                True,
                False,
                "manual",
            )
        ],
    )
    access = GatewayAccessStore(database)
    access.update_sharing(
        enabled=True,
        bind_host="127.0.0.1",
        exposure_warning_acknowledged=True,
    )
    key = access.create_key(
        name="Failing client",
        scopes=["chat.read"],
        concurrency_limit=1,
    )
    app = create_app(
        GatewayService(control, upstreams={"mock": _ExplodingUpstream()}),
        access_store=access,
    )
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app, raise_app_exceptions=False),
        base_url="http://test",
    ) as client:
        yield client, key["key"], database


async def test_unexpected_upstream_error_does_not_leak_concurrency_reservation(
    gateway_with_failing_upstream,
) -> None:
    client, key, database = gateway_with_failing_upstream
    headers = {"Authorization": f"Bearer {key}"}
    body = {
        "model": "mock/mock-model",
        "messages": [{"role": "user", "content": "hi"}],
    }

    first = await client.post("/v1/chat/completions", headers=headers, json=body)
    assert first.status_code == 500
    with sqlite3.connect(database) as connection:
        assert connection.execute(
            "SELECT COUNT(*) FROM gateway_active_reservations"
        ).fetchone()[0] == 0

    # 如果 reservation 泄漏，第二次会被并发限制拦成 429；修复后仍应是上游错误的 500。
    second = await client.post("/v1/chat/completions", headers=headers, json=body)
    assert second.status_code == 500
    with sqlite3.connect(database) as connection:
        assert connection.execute(
            "SELECT COUNT(*) FROM gateway_active_reservations"
        ).fetchone()[0] == 0
