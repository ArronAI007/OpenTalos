"""DeepSeek's native web search endpoint."""

from __future__ import annotations

from typing import Any

import httpx

from .models import SearchResponse, SearchResult


class DeepSeekSearchError(RuntimeError):
    pass


class DeepSeekSearchClient:
    """Small client for ``POST /v1/tools/search``.

    DeepSeek's search endpoint returns ranked title/url/summary rows. It is a
    search API, not a page fetcher; the caller can pass result URLs to the
    existing extractor/fetch tools when full page text is needed.
    """

    def __init__(
        self,
        api_key: str,
        *,
        base_url: str = "https://api.deepseek.com",
        http_client: httpx.AsyncClient | None = None,
        timeout_seconds: float = 20.0,
    ) -> None:
        if not api_key.strip():
            raise ValueError("DeepSeek search requires an API key")
        base = base_url.rstrip("/")
        self.endpoint = f"{base}/tools/search" if base.endswith("/v1") else f"{base}/v1/tools/search"
        self.api_key = api_key.strip()
        self._owns_client = http_client is None
        self._client = http_client or httpx.AsyncClient(timeout=timeout_seconds)

    async def aclose(self) -> None:
        if self._owns_client:
            await self._client.aclose()

    async def search(self, query: str, *, max_results: int = 5) -> SearchResponse:
        try:
            response = await self._client.post(
                self.endpoint,
                headers={"Authorization": f"Bearer {self.api_key}"},
                json={"query": query, "max_results": max(1, min(int(max_results), 20))},
            )
            response.raise_for_status()
            payload: Any = response.json()
        except (httpx.HTTPError, ValueError) as error:
            raise DeepSeekSearchError(f"DeepSeek search failed: {error}") from error
        results = payload.get("results") if isinstance(payload, dict) else None
        if not isinstance(results, list):
            raise DeepSeekSearchError("DeepSeek search returned an unexpected response")
        parsed: list[SearchResult] = []
        for index, item in enumerate(results[: max(1, min(int(max_results), 20))]):
            if not isinstance(item, dict) or not item.get("url"):
                continue
            parsed.append(
                SearchResult(
                    title=str(item.get("title") or item["url"]),
                    url=str(item["url"]),
                    content=str(item.get("summary") or ""),
                    score=float(item.get("rerank_score") or (len(results) - index)),
                )
            )
        return SearchResponse(query=query, results=parsed)
