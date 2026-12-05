from pathlib import Path

import httpx
import pytest

from db import ChatStore
from main import create_app
from model_platform.control_plane import ControlPlaneStore
from model_platform.discovery import ModelDescriptor
from runtime import ChatRuntime


class FakeDiscovery:
    async def discover(self, _account) -> list[ModelDescriptor]:
        return [
            ModelDescriptor(
                model_id="gpt-4o",
                display_name="GPT-4o",
                protocol="openai-chat",
                context_window=128000,
                supports_tools=True,
                supports_thinking=False,
                source="provider",
            )
        ]


@pytest.fixture
async def control_api(tmp_path: Path):
    db_path = tmp_path / "chat.db"
    runtime = ChatRuntime(ChatStore(db_path), trace_dir=tmp_path / "traces")
    app = create_app(
        runtime,
        eval_cases_path=tmp_path / "eval_cases.json",
        model_control_store=ControlPlaneStore(db_path),
        model_discovery=FakeDiscovery(),
    )
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app),
        base_url="http://test",
    ) as client:
        yield client


async def test_control_plane_lists_presets(control_api) -> None:
    response = await control_api.get("/api/model-control/presets")

    assert response.status_code == 200
    presets = {preset["id"]: preset for preset in response.json()["presets"]}
    assert presets["openai"]["backend"] == "openai-compatible"
    assert presets["anthropic"]["backend"] == "anthropic"


async def test_control_plane_account_crud_and_model_discovery(control_api) -> None:
    created_response = await control_api.post(
        "/api/model-control/accounts",
        json={
            "provider": "openai",
            "name": "Primary",
            "backend": "openai-compatible",
            "base_url": "https://api.openai.com/v1",
            "api_key": "sk-secret-1234",
            "proxy_url": "http://127.0.0.1:7890",
        },
    )
    assert created_response.status_code == 201
    created = created_response.json()
    assert created["api_key_masked"].endswith("1234")
    assert "api_key" not in created

    discovered = await control_api.post(
        f"/api/model-control/accounts/{created['id']}/discover"
    )
    assert discovered.status_code == 200
    assert discovered.json()["models"][0]["model_id"] == "gpt-4o"

    listed = await control_api.get(
        "/api/model-control/models", params={"account_id": created["id"]}
    )
    assert listed.json()["models"][0]["display_name"] == "GPT-4o"
    defaults = (await control_api.get("/api/model-control/default-models")).json()["defaults"]
    assert defaults["chat"]["model_id"] == "gpt-4o"
    assert defaults["chat"]["selection"] == "automatic"
    assert "api_key" not in defaults["chat"]
    assert defaults["embedding"] is None

    selected = await control_api.put(
        "/api/model-control/default-models/chat",
        json={"account_id": created["id"], "model_id": "gpt-4o"},
    )
    assert selected.status_code == 200
    assert selected.json()["defaults"]["chat"]["model_id"] == "gpt-4o"
    assert selected.json()["defaults"]["chat"]["selection"] == "manual"

    cleared = await control_api.delete("/api/model-control/default-models/chat")
    assert cleared.status_code == 200
    assert cleared.json()["defaults"]["chat"]["selection"] == "automatic"

    config = (await control_api.get("/api/config")).json()
    assert config["model_name"] == "gpt-4o"

    updated = await control_api.patch(
        f"/api/model-control/accounts/{created['id']}",
        json={"enabled": False, "name": "Primary account"},
    )
    assert updated.status_code == 200
    assert updated.json()["enabled"] is False

    deleted = await control_api.delete(
        f"/api/model-control/accounts/{created['id']}"
    )
    assert deleted.status_code == 204
    assert (await control_api.get("/api/model-control/accounts")).json()["accounts"] == []


async def test_control_plane_rejects_invalid_proxy_url(control_api) -> None:
    response = await control_api.post(
        "/api/model-control/accounts",
        json={
            "provider": "openai",
            "name": "Bad proxy",
            "backend": "openai-compatible",
            "api_key": "secret",
            "proxy_url": "file:///tmp/proxy",
        },
    )

    assert response.status_code == 400
    assert "proxy_url" in response.json()["detail"]


async def test_control_plane_imports_legacy_provider_configs(control_api) -> None:
    legacy = await control_api.post(
        "/api/providers",
        json={
            "name": "Legacy OpenAI",
            "purpose": "chat",
            "backend": "openai-compatible",
            "base_url": "https://api.openai.com/v1",
            "api_key": "sk-legacy",
            "model_name": "gpt-4o",
        },
    )
    assert legacy.status_code == 200
    embedding = await control_api.post(
        "/api/providers",
        json={
            "name": "Legacy Embedding",
            "purpose": "embedding",
            "base_url": "https://embed.example.com/v1",
            "api_key": "embed-key",
            "model_name": "text-embedding-3-small",
        },
    )
    assert embedding.status_code == 200

    imported = await control_api.post("/api/model-control/imports/legacy")
    assert imported.status_code == 200
    assert imported.json()["imported"] == 2
    accounts = (await control_api.get("/api/model-control/accounts")).json()["accounts"]
    assert {account["name"] for account in accounts} == {
        "Legacy OpenAI",
        "Legacy Embedding (Embedding)",
    }


async def test_control_plane_profiles(control_api) -> None:
    created = await control_api.post(
        "/api/model-control/profiles",
        json={"name": "Coding", "payload": {"preferred_models": ["openai/gpt-4o"]}},
    )

    assert created.status_code == 201
    listed = await control_api.get("/api/model-control/profiles")
    assert listed.json()["profiles"][0]["name"] == "Coding"
    deleted = await control_api.delete(
        f"/api/model-control/profiles/{created.json()['id']}"
    )
    assert deleted.status_code == 204


async def test_control_plane_routing_groups(control_api) -> None:
    created = await control_api.post(
        "/api/model-control/routing-groups",
        json={
            "name": "coding",
            "mode": "order",
            "sticky": True,
            "members": [
                {"target": "openai/gpt-4o", "weight": 1},
                {"target": "group/backup", "weight": 2},
            ],
        },
    )

    assert created.status_code == 201
    group = created.json()
    assert group["name"] == "coding"
    listed = await control_api.get("/api/model-control/routing-groups")
    assert listed.json()["groups"][0]["members"][1]["weight"] == 2

    updated = await control_api.patch(
        f"/api/model-control/routing-groups/{group['id']}",
        json={"mode": "smart", "members": [{"target": "openai/gpt-4o"}]},
    )
    assert updated.status_code == 200
    assert updated.json()["mode"] == "smart"
    assert len(updated.json()["members"]) == 1

    deleted = await control_api.delete(
        f"/api/model-control/routing-groups/{group['id']}"
    )
    assert deleted.status_code == 204


async def test_control_plane_quota_and_usage_routes(control_api) -> None:
    account = (
        await control_api.post(
            "/api/model-control/accounts",
            json={
                "provider": "openai",
                "name": "Primary",
                "backend": "openai-compatible",
                "api_key": "secret",
            },
        )
    ).json()
    quota = await control_api.post(
        "/api/model-control/quotas",
        json={
            "account_id": account["id"],
            "window_name": "weekly",
            "remaining": 77,
            "limit_value": 100,
            "unit": "requests",
            "reset_at": "2026-11-20T00:00:00",
        },
    )
    assert quota.status_code == 201
    listed = await control_api.get(
        "/api/model-control/quotas", params={"account_id": account["id"]}
    )
    assert listed.json()["quotas"][0]["remaining"] == 77

    usage = await control_api.get("/api/model-control/usage")
    assert usage.status_code == 200
    assert usage.json()["total_tokens"] == 0

    csv_response = await control_api.get("/api/model-control/usage.csv")
    assert csv_response.status_code == 200
    assert "text/csv" in csv_response.headers["content-type"]
    assert "cached_tokens" in csv_response.text


async def test_control_plane_model_prices_and_currency(control_api) -> None:
    saved = await control_api.put(
        "/api/model-control/prices",
        json={
            "model_id": "mock-model",
            "input_per_mtok": 1.5,
            "output_per_mtok": 6,
            "cached_per_mtok": 0.3,
            "reasoning_per_mtok": 8,
        },
    )
    assert saved.status_code == 200
    assert saved.json()["input_per_mtok"] == 1.5

    currency = await control_api.put(
        "/api/model-control/prices/currency", json={"currency": "CNY"}
    )
    assert currency.status_code == 200
    assert currency.json()["currency"] == "CNY"

    prices = await control_api.get("/api/model-control/prices")
    assert prices.status_code == 200
    assert prices.json()["currency"] == "CNY"
    assert prices.json()["prices"][0]["model_id"] == "mock-model"

    usage = await control_api.get("/api/model-control/usage")
    assert usage.json()["currency"] == "CNY"

    deleted = await control_api.delete(
        "/api/model-control/prices", params={"model_id": "mock-model"}
    )
    assert deleted.status_code == 204
