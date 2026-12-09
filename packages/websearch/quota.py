"""Tavily key quota lookup (GET /usage)."""

from __future__ import annotations

from typing import Any

import httpx


async def fetch_tavily_quota(
    api_key: str, *, client: httpx.AsyncClient | None = None
) -> dict[str, Any]:
    owns = client is None
    client = client or httpx.AsyncClient(timeout=10)
    try:
        response = await client.get(
            "https://api.tavily.com/usage",
            headers={"Authorization": f"Bearer {api_key}", "Accept": "application/json"},
        )
        if response.status_code in {401, 403, 429}:
            return {"known": False, "error": f"HTTP {response.status_code}"}
        if response.status_code >= 400:
            return {"known": False, "error": response.text[:200]}
        payload = response.json()
    except (httpx.HTTPError, ValueError) as error:
        return {"known": False, "error": str(error)}
    finally:
        if owns:
            await client.aclose()
    return parse_tavily_usage(payload)


def _number(source: dict[str, Any], field: str) -> tuple[int | None, bool]:
    """Return (value, present). None means the JSON value was null."""
    if field not in source:
        return None, False
    value = source[field]
    if value is None:
        return None, True
    try:
        return int(float(value)), True
    except (TypeError, ValueError):
        return None, False


def parse_tavily_usage(payload: dict[str, Any]) -> dict[str, Any]:
    key = payload.get("key")
    account = payload.get("account") or {}
    if not isinstance(key, dict):
        return {"known": False, "error": "no key in the reply"}
    plan = account.get("current_plan")
    key_usage, key_usage_ok = _number(key, "usage")
    key_limit, key_limit_ok = _number(key, "limit")
    plan_limit, plan_limit_ok = _number(account, "plan_limit")
    paygo_limit, paygo_ok = _number(account, "paygo_limit")
    paygo_usage, paygo_usage_ok = _number(account, "paygo_usage")
    paygo_left = (
        max(0, (paygo_limit or 0) - (paygo_usage or 0))
        if paygo_ok and paygo_usage_ok and paygo_limit is not None and paygo_usage is not None
        else 0
    )
    if key_limit_ok and key_limit is not None:
        if not key_usage_ok or key_usage is None:
            return {"known": False, "error": "no key usage in the reply"}
        used, limit, of = key_usage, key_limit, "key"
        unlimited = False
    elif plan_limit_ok and plan_limit is not None:
        plan_usage, plan_usage_ok = _number(account, "plan_usage")
        if not plan_usage_ok or plan_usage is None:
            return {"known": False, "error": "no plan usage in the reply"}
        used, limit, of = plan_usage, plan_limit, "plan"
        unlimited = False
    elif plan_limit_ok and plan_limit is None:
        used, limit, of = key_usage or 0, None, "plan"
        unlimited = True
    else:
        return {"known": False, "error": "no plan limit in the reply"}
    used_up = (
        not unlimited
        and limit is not None
        and used >= limit
        and (of == "key" or paygo_left == 0)
    )
    return {
        "known": True,
        "used": used,
        "limit": limit,
        "of": of,
        "plan": plan if isinstance(plan, str) else None,
        "paygo_left": paygo_left,
        "unlimited": unlimited,
        "used_up": used_up,
    }
