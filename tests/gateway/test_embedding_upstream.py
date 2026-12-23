"""OpenAI-compatible embedding upstream client/failover tests (021 T010)."""

from __future__ import annotations

import json

import httpx
import pytest
from gateway.resolver import ResolvedModel
from gateway.upstream import GatewayUpstreamError, OpenAICompatibleUpstream


def _resolved():
    return ResolvedModel(
        account_id="a1", provider="openai", account_name="Primary",
        backend="openai-compatible", base_url="https://example.test/v1",
        api_key="secret", proxy_url=None, model_id="text-embedding-3-small",
        protocol="openai-embedding", purpose="embedding",
    )


async def test_embed_posts_only_supported_fields_and_parses_json() -> None:
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["url"] = str(request.url)
        seen["auth"] = request.headers.get("authorization")
        seen["body"] = json.loads(request.content)
        assert request.method == "POST"
        return httpx.Response(200, json={
            "object": "list",
            "data": [{"object": "embedding", "index": 0, "embedding": [0.1, 0.2]}],
            "usage": {"prompt_tokens": 3, "total_tokens": 3},
        })

    upstream = OpenAICompatibleUpstream(transport=httpx.MockTransport(handler))
    response = await upstream.embed(_resolved(), {
        "input": "hello", "encoding_format": "float", "dimensions": 2, "stream": True,
        "extra": "ignored",
    })
    assert response["data"][0]["embedding"] == [0.1, 0.2]
    assert seen["url"] == "https://example.test/v1/embeddings"
    assert seen["auth"] == "Bearer secret"
    assert seen["body"] == {
        "model": "text-embedding-3-small", "input": "hello",
        "encoding_format": "float", "dimensions": 2,
    }


async def test_embed_rejects_oversized_and_malformed_upstream() -> None:
    big = b"{" + b" " * (17 * 1024 * 1024) + b"}"
    upstream = OpenAICompatibleUpstream(
        transport=httpx.MockTransport(lambda _r: httpx.Response(200, content=big))
    )
    with pytest.raises(GatewayUpstreamError) as error:
        await upstream.embed(_resolved(), {"input": "hi"})
    assert error.value.failure_class == "upstream_malformed" and error.value.status_code == 502
    malformed = OpenAICompatibleUpstream(
        transport=httpx.MockTransport(lambda _r: httpx.Response(200, content=b"not-json"))
    )
    with pytest.raises(GatewayUpstreamError) as error2:
        await malformed.embed(_resolved(), {"input": "hi"})
    assert error2.value.failure_class == "upstream_malformed"
    rejected = OpenAICompatibleUpstream(
        transport=httpx.MockTransport(lambda _r: httpx.Response(400, json={"error": {"message": "bad model"}}))
    )
    with pytest.raises(GatewayUpstreamError) as error3:
        await rejected.embed(_resolved(), {"input": "hi"})
    assert error3.value.status_code == 400 and "bad model" in str(error3.value)
