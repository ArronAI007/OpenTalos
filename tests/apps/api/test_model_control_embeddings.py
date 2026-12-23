"""Model-control embedding endpoints, config, routing-group purpose and admin auth (021)."""

from __future__ import annotations

from pathlib import Path

import httpx
import pytest
from db import ChatStore
from main import create_app
from model_platform.control_plane import ControlPlaneStore
from runtime import ChatRuntime


@pytest.fixture
async def control_api(tmp_path: Path):
    db_path = tmp_path / "chat.db"
    runtime = ChatRuntime(ChatStore(db_path), trace_dir=tmp_path / "traces")
    app = create_app(runtime, model_control_store=ControlPlaneStore(db_path))
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        yield client, app


async def test_embedding_model_endpoints_config_and_routing_purpose(control_api) -> None:
    client, app = control_api
    account = (await client.post("/api/model-control/accounts", json={
        "provider": "openai", "name": "Primary", "backend": "openai-compatible",
        "base_url": "https://example.test/v1", "api_key": "sk-secret-1234",
    })).json()
    created = await client.post(
        f"/api/model-control/accounts/{account['id']}/models",
        json={"model_id": "text-embedding-3-small", "purpose": "embedding"},
    )
    assert created.status_code == 201, created.text
    model = created.json()
    assert model["purpose"] == "embedding" and model["protocol"] == "openai-embedding"
    assert model["source"] == "manual"
    chat_model = await client.post(
        f"/api/model-control/accounts/{account['id']}/models",
        json={"model_id": "gpt-4o", "purpose": "chat"},
    )
    assert chat_model.status_code == 201
    duplicate = await client.post(
        f"/api/model-control/accounts/{account['id']}/models",
        json={"model_id": "text-embedding-3-small", "purpose": "embedding"},
    )
    assert duplicate.status_code == 409
    patched = await client.patch(
        f"/api/model-control/models/{model['id']}",
        json={"display_name": "Embedding Small"},
    )
    assert patched.status_code == 200 and patched.json()["display_name"] == "Embedding Small"
    assert (await client.patch(
        "/api/model-control/models/missing", json={"purpose": "embedding"}
    )).status_code == 404
    config = await client.get("/api/model-control/embedding-config")
    assert config.status_code == 200
    assert config.json() == {
        "max_inputs": 128, "max_chars_per_input": 32000, "max_total_chars": 256000,
    }
    assert "updated_at" not in config.json()
    bad_config = await client.put("/api/model-control/embedding-config",
                                  json={"max_inputs": 0})
    assert bad_config.status_code == 400
    updated = await client.put("/api/model-control/embedding-config",
                               json={"max_inputs": 64})
    assert updated.status_code == 200 and updated.json()["max_inputs"] == 64
    unknown_config = await client.put("/api/model-control/embedding-config",
                                      json={"bogus": 1})
    assert unknown_config.status_code == 400
    defaulted = await client.put(
        "/api/model-control/default-models/embedding",
        json={"account_id": account["id"], "model_id": "text-embedding-3-small"},
    )
    assert defaulted.status_code == 200
    assert defaulted.json()["defaults"]["embedding"]["model_id"] == "text-embedding-3-small"
    group = await client.post("/api/model-control/routing-groups", json={
        "name": "embed", "mode": "order", "purpose": "embedding",
        "members": [{"target": "openai/Primary/text-embedding-3-small"}],
    })
    assert group.status_code == 201, group.text
    assert group.json()["purpose"] == "embedding"
    # unknown target is accepted; known chat target is rejected
    unknown_target = await client.post("/api/model-control/routing-groups", json={
        "name": "unknown", "mode": "order", "purpose": "embedding",
        "members": [{"target": "missing/model"}],
    })
    assert unknown_target.status_code == 201
    bad = await client.post("/api/model-control/routing-groups", json={
        "name": "bad2", "mode": "order", "purpose": "embedding",
        "members": [{"target": "openai/Primary/gpt-4o"}],
    })
    assert bad.status_code == 400
    # tenant member is rejected on admin endpoint and gets admin.denied audit
    billing = app.state.billing
    billing.auth.create_tenant(name="Tenant", owner_username="owner", owner_password="secret1")
    token = billing.auth.login("owner", "secret1")["token"]
    denied = await client.post(
        f"/api/model-control/accounts/{account['id']}/models",
        headers={"Authorization": f"Bearer {token}"},
        json={"model_id": "other-embed", "purpose": "embedding"},
    )
    assert denied.status_code == 403
    with billing.store._connect() as connection:
        rows = connection.execute(
            "SELECT action FROM tenant_audit_log WHERE action = 'admin.denied'"
        ).fetchall()
    assert rows
    # embedding-config malformed value types
    bad_bool = await client.put("/api/model-control/embedding-config",
                                json={"max_inputs": True})
    assert bad_bool.status_code == 400
