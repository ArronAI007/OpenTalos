"""Small builders for gateway ledger rows shared by usage-contract tests.

Kept deliberately dumb: one function inserts one finished request, with the
fields the usage contract cares about (tokens, cost, billable, parent, time).
"""

from __future__ import annotations

import datetime
from typing import Any

from gateway.request_log import GatewayRequestLog

# 009 §10.3 固定样例：total = 1170，命中率 = 1000 / 1100。
FIXED_SAMPLE = {
    "input_tokens": 100,
    "output_tokens": 50,
    "cached_tokens": 1000,
    "cache_write_tokens": 20,
}
FIXED_TOTAL = 1170

DEFAULT_TIME = datetime.datetime(2026, 12, 7, 10, 0, 0)


def record(
    log: GatewayRequestLog,
    *,
    created_at: datetime.datetime | None = None,
    status: str = "ok",
    model: str = "gpt-4o",
    client_name: str = "Codex",
    provider: str = "openai",
    account_name: str = "primary",
    session_id: str | None = None,
    parent_request_id: str | None = None,
    attempt: int = 1,
    billable: int = 1,
    cost_usd: float | None = 0.0,
    **tokens: Any,
) -> dict[str, Any]:
    """Insert one finished request and return the stored row."""
    started = log.start(
        model_requested=model,
        stream=True,
        client="test",
        client_name=client_name,
        session_id=session_id,
        parent_request_id=parent_request_id,
        attempt=attempt,
    )
    log.finish(
        started["id"],
        status=status,
        model_resolved=model,
        provider=provider,
        account_name=account_name,
        http_status=200 if status == "ok" else 500,
        duration_ms=1000,
        billable=billable,
        cost_usd=cost_usd,
        input_tokens=int(tokens.get("input_tokens", 0)),
        output_tokens=int(tokens.get("output_tokens", 0)),
        cached_tokens=int(tokens.get("cached_tokens", 0)),
        cache_write_tokens=int(tokens.get("cache_write_tokens", 0)),
        reasoning_tokens=int(tokens.get("reasoning_tokens", 0)),
    )
    when = created_at or DEFAULT_TIME
    # start() stamps "now"; the contract tests need controllable local times.
    with log._connect() as connection:
        connection.execute(
            "UPDATE gateway_requests SET created_at = ? WHERE id = ?",
            (when.strftime("%Y-%m-%dT%H:%M:%S.%f"), started["id"]),
        )
    return log.get(started["id"]) or {}


def record_fixed(log: GatewayRequestLog, **overrides: Any) -> dict[str, Any]:
    """Insert the 009 fixed-sample request (100 / 50 / 1000 / 20)."""
    return record(log, **{**FIXED_SAMPLE, **overrides})


__all__ = ["DEFAULT_TIME", "FIXED_SAMPLE", "FIXED_TOTAL", "record", "record_fixed"]
