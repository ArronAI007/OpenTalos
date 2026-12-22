"""Integer micros money helpers and idempotency keys (017)."""

from __future__ import annotations

import hashlib

MICROS = 1_000_000


def ceil_div(numerator: int, denominator: int) -> int:
    if denominator <= 0:
        raise ValueError("denominator must be positive")
    if numerator <= 0:
        return 0
    return -(-numerator // denominator)


def charge_micros(
    *,
    input_tokens: int,
    output_tokens: int,
    cached_tokens: int,
    reasoning_tokens: int,
    prices: dict[str, int],
) -> int:
    """Customer charge in micros using ceil rounding; non-zero usage >= 1 micro."""
    tokens_in = max(0, int(input_tokens))
    tokens_out = max(0, int(output_tokens))
    tokens_cached = max(0, int(cached_tokens))
    tokens_reasoning = max(0, int(reasoning_tokens))
    # cached/reasoning tokens are subsets in usage stats but priced separately;
    # bill regular input minus cached, and output already includes reasoning at
    # standard rate unless reasoning rate provided.
    regular_input = max(0, tokens_in - tokens_cached)
    regular_output = max(0, tokens_out - tokens_reasoning)
    total = (
        regular_input * int(prices.get("input_per_mtok_micros", 0))
        + tokens_cached * int(prices.get("cached_per_mtok_micros", prices.get("input_per_mtok_micros", 0)))
        + regular_output * int(prices.get("output_per_mtok_micros", 0))
        + tokens_reasoning * int(prices.get("reasoning_per_mtok_micros", prices.get("output_per_mtok_micros", 0)))
    )
    if total <= 0:
        return 0
    return max(1, ceil_div(total, MICROS))


def estimate_charge_micros(
    *,
    estimated_input_tokens: int,
    max_tokens: int,
    prices: dict[str, int],
    safety_basis_points: int = 12000,
) -> int:
    """Conservative pre-authorization ceiling in micros."""
    input_cost = max(0, int(estimated_input_tokens)) * int(prices.get("input_per_mtok_micros", 0))
    output_cost = max(0, int(max_tokens)) * int(prices.get("output_per_mtok_micros", 0))
    total = (input_cost + output_cost) * max(1, int(safety_basis_points)) // 10000
    if total <= 0:
        return 0
    return max(1, ceil_div(total, MICROS))


def idempotency_key(kind: str, ref: str) -> str:
    """Deterministic idempotency key for wallet ledger writes."""
    digest = hashlib.sha256(f"{kind}:{ref}".encode("utf-8")).hexdigest()[:24]
    return f"{kind}:{digest}"


def usd_to_micros(value: float | None) -> int:
    if value is None:
        return 0
    return max(0, int(round(float(value) * MICROS)))
