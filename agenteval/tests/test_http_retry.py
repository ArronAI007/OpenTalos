from __future__ import annotations

from typing import Any

import httpx
import pytest

from agenteval.datasets import _fetch_rows
from agenteval.http_retry import get_json, retry_delay


def _client(handler) -> httpx.AsyncClient:
    return httpx.AsyncClient(transport=httpx.MockTransport(handler))


async def test_get_json_retries_rate_limits_with_backoff() -> None:
    calls: list[str] = []
    sleeps: list[float] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(str(request.url))
        if len(calls) == 1:
            return httpx.Response(429, headers={"Retry-After": "3"})
        if len(calls) == 2:
            return httpx.Response(503)
        return httpx.Response(200, json={"ok": True})

    async def fake_sleep(seconds: float) -> None:
        sleeps.append(seconds)

    async with _client(handler) as client:
        payload = await get_json(
            client,
            "https://data.test/rows",
            attempts=4,
            base_delay=1.0,
            sleep=fake_sleep,
        )

    assert payload == {"ok": True}
    assert len(calls) == 3
    # Retry-After (3s) beats the exponential backoff for the first retry.
    assert sleeps == [3.0, 2.0]


async def test_get_json_gives_up_after_the_last_attempt() -> None:
    attempts = 0

    def handler(_request: httpx.Request) -> httpx.Response:
        nonlocal attempts
        attempts += 1
        return httpx.Response(429)

    async def fake_sleep(_seconds: float) -> None:
        return None

    async with _client(handler) as client:
        with pytest.raises(httpx.HTTPStatusError, match="rate limited"):
            await get_json(
                client,
                "https://data.test/rows",
                attempts=3,
                sleep=fake_sleep,
            )
    assert attempts == 3


async def test_get_json_does_not_retry_client_errors() -> None:
    calls = 0

    def handler(_request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return httpx.Response(404)

    async with _client(handler) as client:
        with pytest.raises(httpx.HTTPStatusError):
            await get_json(client, "https://data.test/rows")
    assert calls == 1


def test_retry_delay_caps_and_ignores_bad_headers() -> None:
    request = httpx.Request("GET", "https://data.test/rows")
    throttled = httpx.Response(
        429, headers={"Retry-After": "120"}, request=request
    )
    assert retry_delay(throttled, 0, base=1.0, cap=60.0) == 60.0
    garbage = httpx.Response(
        429, headers={"Retry-After": "soon"}, request=request
    )
    assert retry_delay(garbage, 2, base=1.0, cap=60.0) == 4.0
    assert retry_delay(None, 0, base=1.0, cap=60.0) == 1.0


async def test_fetch_rows_retries_a_throttled_page(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    pages: list[dict[str, Any]] = []
    throttled = {"count": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        offset = dict(request.url.params)["offset"]
        if offset == "0":
            pages.append({"offset": offset})
            return httpx.Response(
                200,
                json={
                    "num_rows_total": 2,
                    "rows": [{"row": {"value": 1}}],
                },
            )
        if throttled["count"] == 0:
            throttled["count"] += 1
            return httpx.Response(429, headers={"Retry-After": "0"})
        pages.append({"offset": offset})
        return httpx.Response(
            200,
            json={"num_rows_total": 2, "rows": [{"row": {"value": 2}}]},
        )

    async def fake_sleep(_seconds: float) -> None:
        return None

    monkeypatch.setattr("agenteval.datasets._PAGE_DELAY", 0.0)
    monkeypatch.setattr("agenteval.http_retry._default_sleep", fake_sleep)

    async with _client(handler) as client:
        rows = await _fetch_rows(client, "owner/dataset", "test", config="all")

    assert rows == [{"value": 1}, {"value": 2}]
    assert pages == [{"offset": "0"}, {"offset": "1"}]
    assert throttled["count"] == 1
