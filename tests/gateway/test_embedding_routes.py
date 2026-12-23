"""Embeddings gateway endpoint contract tests (021 US1/T009)."""

from __future__ import annotations

import base64
import struct

import httpx
from gateway.service import GatewayService
from gateway_access.store import GatewayAccessStore
from model_platform.control_plane import ControlPlaneStore
from model_platform.discovery import ModelDescriptor

from apps.gateway.main import create_app


class FakeEmbeddingUpstream:
    def __init__(self, *, response=None, calls=None):
        self.response = response
        self.calls = calls if calls is not None else []
        self.fail = False

    async def complete(self, resolved, payload):
        raise AssertionError("not used")

    async def stream(self, resolved, payload):
        raise AssertionError("not used")

    async def embed(self, resolved, payload):
        self.calls.append(payload)
        if self.fail:
            raise RuntimeError("should not be called")
        if callable(self.response):
            return self.response(resolved, payload)
        if self.response is not None:
            return self.response
        texts = payload["input"] if isinstance(payload["input"], list) else [payload["input"]]
        encoding = payload.get("encoding_format", "float")
        data = []
        for index, text in enumerate(texts):
            vector = [float((len(text) + index) % 5) + 0.1, 0.2]
            if encoding == "base64":
                encoded = base64.b64encode(b"".join(struct.pack("<f", v) for v in vector)).decode()
                data.append({"object": "embedding", "index": index, "embedding": encoded})
            else:
                data.append({"object": "embedding", "index": index, "embedding": vector})
        return {"object": "list", "data": data, "model": resolved.model_id,
                "usage": {"prompt_tokens": 7, "total_tokens": 7}}


async def _client(tmp_path, monkeypatch, *, upstream=None, billing=None):
    db = tmp_path / "embed.db"
    monkeypatch.setenv("OPENTALOS_DB_PATH", str(db))
    monkeypatch.delenv("OPENTALOS_BILLING_ENABLED", raising=False)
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
    fake = upstream or FakeEmbeddingUpstream()
    app = create_app(
        GatewayService(store, upstreams={"openai-compatible": fake}),
        access_store=GatewayAccessStore(db),
        billing_service=billing,
    )
    client = httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test")
    return client, fake, store, account


async def test_embeddings_success_single_batch_base64_and_validation(tmp_path, monkeypatch) -> None:
    client, fake, _store, _account = await _client(tmp_path, monkeypatch)
    headers = {"Authorization": "Bearer opentalos-local"}
    try:
        single = await client.post("/v1/embeddings", headers=headers, json={
            "model": "text-embedding-3-small", "input": "hello",
        })
        assert single.status_code == 200, single.text
        body = single.json()
        assert body["object"] == "list" and body["model"] == "text-embedding-3-small"
        assert body["usage"] == {"prompt_tokens": 7, "total_tokens": 7}
        assert body["data"][0]["index"] == 0 and len(body["data"][0]["embedding"]) == 2
        assert "x-opentalos-request-id" in {k.lower() for k in single.headers}
        batch = await client.post("/v1/embeddings", headers=headers, json={
            "model": "text-embedding-3-small", "input": ["a", "bb"], "encoding_format": "float",
            "dimensions": 2,
        })
        assert batch.status_code == 200
        assert [item["index"] for item in batch.json()["data"]] == [0, 1]
        assert fake.calls[-1] == {
            "model": "text-embedding-3-small", "input": ["a", "bb"],
            "encoding_format": "float", "dimensions": 2,
        }
        encoded = await client.post("/v1/embeddings", headers=headers, json={
            "model": "text-embedding-3-small", "input": ["a", "bb"], "encoding_format": "base64",
        })
        assert encoded.status_code == 200
        decoded = [base64.b64decode(item["embedding"]) for item in encoded.json()["data"]]
        assert all(len(item) == 8 for item in decoded)
        before_calls = len(fake.calls)
        for payload in (
            {"input": "hi"},
            {"model": "text-embedding-3-small", "input": ""},
            {"model": "text-embedding-3-small", "input": ["ok", "  "]},
            {"model": "text-embedding-3-small", "input": "hi", "encoding_format": "xml"},
            {"model": "text-embedding-3-small", "input": "hi", "dimensions": 0},
            {"model": "text-embedding-3-small", "input": "hi", "dimensions": True},
            {"model": "text-embedding-3-small", "input": "hi", "stream": True},
            {"model": "gpt-4o", "input": "hi"},
        ):
            response = await client.post("/v1/embeddings", headers=headers, json=payload)
            assert response.status_code == 400, (payload, response.text)
            assert response.json()["error"]["class"] == "invalid_request"
        assert len(fake.calls) == before_calls
        oversized = await client.post("/v1/embeddings", headers=headers, json={
            "model": "text-embedding-3-small", "input": ["x" * 32001],
        })
        assert oversized.status_code == 413 and oversized.json()["error"]["class"] == "invalid_request"
        unknown = await client.post("/v1/embeddings", headers=headers, json={
            "model": "missing", "input": "hi",
        })
        assert unknown.status_code == 404
        malformed = await client.post(
            "/v1/embeddings", headers={**headers, "content-type": "application/json"},
            content="{not-json",
        )
        assert malformed.status_code == 400 and malformed.json()["error"]["class"] == "invalid_request"
    finally:
        await client.aclose()


async def test_embedding_response_normalization_and_bad_upstream(tmp_path, monkeypatch) -> None:
    def reordered(resolved, payload):
        return {
            "object": "list",
            "data": [
                {"object": "embedding", "index": 1, "embedding": [0.2, 0.3]},
                {"object": "embedding", "index": 0, "embedding": [0.1, 0.2]},
            ],
            "model": "upstream",
            "usage": {"prompt_tokens": 5, "total_tokens": 99},
        }
    client, _fake, _store, _account = await _client(
        tmp_path, monkeypatch, upstream=FakeEmbeddingUpstream(response=reordered)
    )
    headers = {"Authorization": "Bearer opentalos-local"}
    try:
        response = await client.post("/v1/embeddings", headers=headers, json={
            "model": "text-embedding-3-small", "input": ["first", "second"],
        })
        assert response.status_code == 200
        body = response.json()
        assert [x["index"] for x in body["data"]] == [0, 1]
        assert body["data"][0]["embedding"] == [0.1, 0.2]
        assert body["usage"] == {"prompt_tokens": 5, "total_tokens": 5}
    finally:
        await client.aclose()
    malformed = await _client(
        tmp_path / "bad", monkeypatch,
        upstream=FakeEmbeddingUpstream(response={"data": [{"index": 2, "embedding": [1]}]}),
    )
    client2, _f2, _s2, _a2 = malformed
    try:
        bad = await client2.post("/v1/embeddings", headers=headers, json={
            "model": "text-embedding-3-small", "input": "hello",
        })
        assert bad.status_code == 502 and bad.json()["error"]["class"] == "upstream_malformed"
    finally:
        await client2.aclose()
