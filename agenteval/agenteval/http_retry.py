"""Polite HTTP helpers for the public Hugging Face rows API.

``datasets-server`` throttles bursts with HTTP 429 (and occasionally 5xx): a
14k-row benchmark like MMLU is ~140 paginated requests, which is enough to trip
the anonymous rate limit halfway through an import. Requests are retried with
exponential backoff that honours ``Retry-After``, and paginated callers pace
themselves between pages instead of hammering the endpoint.
"""

from __future__ import annotations

import asyncio
import os
from collections.abc import Awaitable, Callable
from typing import Any

import httpx

RETRY_STATUSES = frozenset({408, 425, 429, 500, 502, 503, 504})
DEFAULT_ATTEMPTS = 9
DEFAULT_BASE_DELAY = 1.5
DEFAULT_MAX_DELAY = 90.0
# Pacing between consecutive pages of one import (~0.25s keeps 140 pages under
# the burst limit while adding well under a minute to the whole download).
DEFAULT_PAGE_DELAY = 0.25


_HUB_TOKEN_ENVS = ("HF_TOKEN", "HUGGING_FACE_HUB_TOKEN")


def hub_headers() -> dict[str, str]:
    """Optional Hugging Face token: raises rate limits and unlocks gated data."""
    for name in _HUB_TOKEN_ENVS:
        token = os.environ.get(name, "").strip()
        if token:
            return {"Authorization": f"Bearer {token}"}
    return {}


async def _default_sleep(seconds: float) -> None:
    await asyncio.sleep(seconds)


def retry_delay(
    response: httpx.Response | None,
    attempt: int,
    *,
    base: float = DEFAULT_BASE_DELAY,
    cap: float = DEFAULT_MAX_DELAY,
) -> float:
    """Exponential backoff, raised to ``Retry-After`` when the server sends one."""
    delay = base * (2**attempt)
    if response is not None:
        raw = (response.headers.get("Retry-After") or "").strip()
        if raw:
            try:
                parsed = float(raw)
            except ValueError:
                parsed = None
            if parsed is not None and parsed >= 0:
                delay = max(delay, parsed)
    return min(delay, cap)


async def _get_with_retry(
    client: httpx.AsyncClient,
    url: str,
    *,
    params: dict[str, Any] | None = None,
    headers: dict[str, str] | None = None,
    attempts: int = DEFAULT_ATTEMPTS,
    base_delay: float = DEFAULT_BASE_DELAY,
    max_delay: float = DEFAULT_MAX_DELAY,
    sleep: Callable[[float], Awaitable[Any]] | None = None,
) -> httpx.Response:
    pause = sleep or _default_sleep
    last: httpx.Response | None = None
    for attempt in range(max(1, attempts)):
        response = await client.get(url, params=params, headers=headers)
        if response.status_code not in RETRY_STATUSES:
            response.raise_for_status()
            return response
        last = response
        if attempt + 1 >= max(1, attempts):
            break
        await pause(
            retry_delay(response, attempt, base=base_delay, cap=max_delay)
        )
    assert last is not None
    detail = (
        "rate limited by datasets-server; wait a moment and retry"
        if last.status_code == 429
        else "server error"
    )
    raise httpx.HTTPStatusError(
        f"HTTP {last.status_code} after {attempts} attempts ({detail}): {last.request.url}",
        request=last.request,
        response=last,
    )


async def get_json(
    client: httpx.AsyncClient,
    url: str,
    *,
    params: dict[str, Any] | None = None,
    headers: dict[str, str] | None = None,
    attempts: int = DEFAULT_ATTEMPTS,
    base_delay: float = DEFAULT_BASE_DELAY,
    max_delay: float = DEFAULT_MAX_DELAY,
    sleep: Callable[[float], Awaitable[Any]] | None = None,
) -> Any:
    """GET ``url`` as JSON, retrying rate-limit and transient server errors."""
    response = await _get_with_retry(
        client,
        url,
        params=params,
        headers=headers,
        attempts=attempts,
        base_delay=base_delay,
        max_delay=max_delay,
        sleep=sleep,
    )
    return response.json()


async def get_bytes(
    client: httpx.AsyncClient,
    url: str,
    *,
    params: dict[str, Any] | None = None,
    headers: dict[str, str] | None = None,
    attempts: int = DEFAULT_ATTEMPTS,
    base_delay: float = DEFAULT_BASE_DELAY,
    max_delay: float = DEFAULT_MAX_DELAY,
    sleep: Callable[[float], Awaitable[Any]] | None = None,
) -> bytes:
    """GET ``url`` as raw bytes with the same retry/backoff policy."""
    response = await _get_with_retry(
        client,
        url,
        params=params,
        headers=headers,
        attempts=attempts,
        base_delay=base_delay,
        max_delay=max_delay,
        sleep=sleep,
    )
    return response.content


__all__ = [
    "DEFAULT_ATTEMPTS",
    "DEFAULT_BASE_DELAY",
    "DEFAULT_MAX_DELAY",
    "DEFAULT_PAGE_DELAY",
    "RETRY_STATUSES",
    "get_bytes",
    "hub_headers",
    "get_json",
    "retry_delay",
]
