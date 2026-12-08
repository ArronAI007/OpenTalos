"""Brave/Exa search providers in the rotating client."""

from __future__ import annotations

import httpx
import pytest

from websearch.key_rotation import RotatingTavilyClient, SearchKeyStore


def _client(handler) -> httpx.AsyncClient:
    return httpx.AsyncClient(transport=httpx.MockTransport(handler))


@pytest.mark.asyncio
async def test_brave_search(tmp_path) -> None:
    store = SearchKeyStore(tmp_path / "chat.db")
    store.add_key(provider="brave", name="b", api_key="bk")

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.headers["x-subscription-token"] == "bk"
        assert request.url.params["q"] == "hello"
        return httpx.Response(200, json={"web": {"results": [
            {"title": "A", "url": "https://a", "description": "desc"}
        ]}})

    client = _client(handler)
    result = await RotatingTavilyClient(store, client=client).search("hello", max_results=3)
    await client.aclose()
    assert result.results[0].title == "A"
    assert result.results[0].url == "https://a"


@pytest.mark.asyncio
async def test_exa_search(tmp_path) -> None:
    store = SearchKeyStore(tmp_path / "chat.db")
    store.add_key(provider="exa", name="e", api_key="ek")

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.headers["x-api-key"] == "ek"
        return httpx.Response(200, json={"results": [
            {"title": "B", "url": "https://b", "text": "body", "score": 0.8}
        ]})

    client = _client(handler)
    result = await RotatingTavilyClient(store, client=client).search("q")
    await client.aclose()
    assert result.results[0].content == "body"
