"""Tavily /usage parsing (official quota)."""

from __future__ import annotations

import httpx
import pytest

from websearch.quota import fetch_tavily_quota, parse_tavily_usage


def test_parse_key_limit_and_plan_limit() -> None:
    key = parse_tavily_usage(
        {"key": {"usage": 10, "limit": 100}, "account": {"current_plan": "free"}}
    )
    assert key["known"] and key["used"] == 10 and key["of"] == "key"
    plan = parse_tavily_usage(
        {
            "key": {"usage": 3, "limit": None},
            "account": {"plan_usage": 50, "plan_limit": 1000, "current_plan": "pro"},
        }
    )
    assert plan["of"] == "plan" and plan["limit"] == 1000 and plan["plan"] == "pro"


def test_unlimited_plan() -> None:
    quota = parse_tavily_usage(
        {"key": {"usage": 7, "limit": None}, "account": {"plan_limit": None}}
    )
    assert quota["unlimited"] is True and quota["used"] == 7


@pytest.mark.asyncio
async def test_fetch_quota_uses_bearer_key() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.headers["authorization"] == "Bearer tvly-x"
        assert request.url.path == "/usage"
        return httpx.Response(
            200, json={"key": {"usage": 1, "limit": 10}, "account": {}}
        )

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    quota = await fetch_tavily_quota("tvly-x", client=client)
    await client.aclose()
    assert quota["known"] and quota["limit"] == 10
