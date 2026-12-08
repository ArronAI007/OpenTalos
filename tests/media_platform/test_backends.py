"""OpenAI image backend payloads and URL fallback (015 T043 coverage)."""

from __future__ import annotations

import base64
import json

import httpx
import pytest

from media_platform.backends import OpenAIImageBackend


@pytest.mark.asyncio
async def test_generate_posts_model_and_decodes_b64() -> None:
    captured: dict = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["payload"] = json.loads(request.content)
        captured["auth"] = request.headers["authorization"]
        encoded = base64.b64encode(b"png-bytes").decode()
        return httpx.Response(200, json={"data": [{"b64_json": encoded}]})

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    backend = OpenAIImageBackend("sk-test", model="gpt-image-2", client=client)
    media = await backend.generate("a cat", size="512x512")
    await client.aclose()
    assert captured["payload"] == {"model": "gpt-image-2", "prompt": "a cat", "size": "512x512"}
    assert captured["auth"] == "Bearer sk-test"
    assert media.data == b"png-bytes"
    assert media.mime_type == "image/png"


@pytest.mark.asyncio
async def test_generate_falls_back_to_url_and_propagates_errors() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/images/generations"):
            return httpx.Response(200, json={"data": [{"url": "https://img.example/a.png"}]})
        if request.url.host == "img.example":
            return httpx.Response(200, content=b"downloaded")
        return httpx.Response(500)

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    backend = OpenAIImageBackend("sk-test", client=client)
    media = await backend.generate("x", size="256x256")
    await client.aclose()
    assert media.data == b"downloaded"

    failing = httpx.AsyncClient(
        transport=httpx.MockTransport(lambda request: httpx.Response(400, json={"error": "bad"}))
    )
    with pytest.raises(httpx.HTTPStatusError):
        await OpenAIImageBackend("sk", client=failing).generate("x", size="256x256")
    await failing.aclose()
