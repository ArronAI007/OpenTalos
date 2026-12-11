from __future__ import annotations

from types import SimpleNamespace

import httpx
import pytest

from websearch.deepseek_search import DeepSeekSearchClient
from websearch.fetch import WebFetchTool
from websearch.models import SearchResponse, SearchResult


@pytest.mark.asyncio
async def test_deepseek_search_client_parses_results() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/v1/tools/search"
        assert request.headers["authorization"] == "Bearer secret"
        return httpx.Response(
            200,
            json={
                "results": [
                    {
                        "title": "Result",
                        "url": "https://example.com",
                        "summary": "Summary",
                        "rerank_score": 0.9,
                    }
                ]
            },
        )

    client = DeepSeekSearchClient(
        "secret",
        http_client=httpx.AsyncClient(transport=httpx.MockTransport(handler)),
    )
    response = await client.search("query")
    assert response.results[0].url == "https://example.com"
    assert response.results[0].content == "Summary"


@pytest.mark.asyncio
async def test_web_fetch_uses_deepseek_search_when_configured() -> None:
    class Search:
        async def search(self, query: str, *, max_results: int = 5) -> SearchResponse:
            assert query == "OpenTalos"
            return SearchResponse(
                query=query,
                results=[
                    SearchResult(
                        title="OpenTalos",
                        url="https://example.com/opentalos",
                        content="project",
                        score=1,
                    )
                ],
            )

    service = SimpleNamespace(
        privacy=SimpleNamespace(
            mask_text=lambda text, scope: SimpleNamespace(text=text)
        )
    )
    tool = WebFetchTool(service, search=Search())  # type: ignore[arg-type]
    outcome = await tool.acall({"query": "OpenTalos"})
    assert outcome.status.value == "ok"
    assert "https://example.com/opentalos" in str(outcome.output)
