"""Purpose-aware resolver/routing and embedding failover tests (021 T016)."""

from __future__ import annotations

import httpx
from gateway.resolver import ModelResolutionError, ModelResolver
from gateway.routing import RoutingEngine, RoutingError
from gateway.service import GatewayService
from gateway_access.store import GatewayAccessStore
from model_platform.control_plane import ControlPlaneStore
from model_platform.discovery import ModelDescriptor

from apps.gateway.main import create_app
from tests.fixtures.embedding_upstream import FakeEmbeddingUpstream


async def test_embedding_routing_group_failover_and_purpose_mismatch(tmp_path, monkeypatch) -> None:
    db = tmp_path / "chat.db"
    monkeypatch.setenv("OPENTALOS_DB_PATH", str(db))
    store = ControlPlaneStore(db)
    first = store.create_account(provider="openai", name="First", backend="openai-compatible",
                                 base_url="https://a.test/v1", api_key="k1")
    second = store.create_account(provider="openai", name="Second", backend="openai-compatible",
                                  base_url="https://b.test/v1", api_key="k2")
    store.replace_models(first["id"], [
        ModelDescriptor("emb-a", "A", "openai-embedding", None, False, False, "provider", purpose="embedding"),
        ModelDescriptor("gpt-4o", "Chat", "openai-chat", 128000, True, False, "provider"),
    ])
    store.replace_models(second["id"], [
        ModelDescriptor("emb-b", "B", "openai-embedding", None, False, False, "provider", purpose="embedding"),
    ])
    group = store.create_routing_group(
        name="embed", mode="order", purpose="embedding",
        members=[
            {"target": "openai/First/emb-a"},
            {"target": "openai/Second/emb-b"},
        ],
    )
    assert group["purpose"] == "embedding"
    resolver = ModelResolver(store)
    assert len(resolver.candidates("emb-a", purpose="embedding")) == 1
    try:
        resolver.candidates("gpt-4o", purpose="embedding")
    except ModelResolutionError as error:
        assert error.status_code == 400 and error.failure_class == "invalid_request"
    else:
        raise AssertionError("expected purpose mismatch")
    engine = RoutingEngine(store)
    assert engine.decide("group/embed", purpose="embedding").candidates[0].model_id == "emb-a"
    try:
        engine.decide("group/embed", purpose="chat")
    except RoutingError as error:
        assert error.status_code == 400
    else:
        raise AssertionError("expected routing group purpose mismatch")
    # first candidate fails retryably -> second succeeds
    class FailingFirst(FakeEmbeddingUpstream):
        async def embed(self, resolved, payload):
            if resolved.model_id == "emb-a":
                raise OSError("network down")
            return await super().embed(resolved, payload)
    fake = FailingFirst()
    app = create_app(
        GatewayService(store, upstreams={"openai-compatible": fake}),
        access_store=GatewayAccessStore(db),
    )
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
        response = await client.post("/v1/embeddings", headers={"Authorization": "Bearer opentalos-local"},
                                     json={"model": "group/embed", "input": "hi"})
        assert response.status_code == 200, response.text
        assert response.json()["model"] == "group/embed"
        with store._connect() as connection:
            row = connection.execute("SELECT * FROM gateway_requests WHERE status = 'ok'").fetchone()
            assert row["model_resolved"] == "emb-b"
            attempts = connection.execute("SELECT COUNT(*) FROM gateway_requests WHERE parent_request_id = ?", (row["id"],)).fetchone()[0]
            assert attempts == 1
