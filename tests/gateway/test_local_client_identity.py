from pathlib import Path

import httpx
import pytest

from apps.gateway.main import create_app
from gateway.service import GatewayService
from gateway_access.store import GatewayAccessStore
from model_platform.control_plane import ControlPlaneStore
from model_platform.discovery import ModelDescriptor


@pytest.fixture
async def local_gateway(tmp_path: Path):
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
        [ModelDescriptor("mock-model", "Mock", "mock", None, True, False, "manual")],
    )
    access = GatewayAccessStore(database)
    app = create_app(GatewayService(control), access_store=access)
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app, client=("127.0.0.1", 12345)),
        base_url="http://test",
    ) as client:
        yield client


async def test_loopback_local_token_is_accepted_and_records_client_name(
    local_gateway,
) -> None:
    response = await local_gateway.post(
        "/v1/chat/completions",
        headers={
            "Authorization": "Bearer opentalos-local",
            "X-OpenTalos-Client": "codex",
        },
        json={
            "model": "mock/mock-model",
            "messages": [{"role": "user", "content": "hello"}],
        },
    )

    assert response.status_code == 200
    requests = (await local_gateway.get("/v1/magpie/requests")).json()["requests"]
    assert requests[0]["client_name"] == "codex"


async def test_local_token_is_not_accepted_from_a_remote_client(tmp_path: Path) -> None:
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
        [ModelDescriptor("mock-model", "Mock", "mock", None, True, False, "manual")],
    )
    access = GatewayAccessStore(database)
    app = create_app(GatewayService(control), access_store=access)
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app, client=("203.0.113.10", 12345)),
        base_url="http://test",
    ) as client:
        response = await client.post(
            "/v1/chat/completions",
            headers={"Authorization": "Bearer opentalos-local"},
            json={
                "model": "mock/mock-model",
                "messages": [{"role": "user", "content": "hello"}],
            },
        )

    assert response.status_code == 403
