"""Model price estimates used when no user price is configured.

Prices are USD per million tokens. They are estimates for common model
families and can always be overridden in Settings -> Models -> Pricing.
"""

from __future__ import annotations

from typing import Any

DEFAULT_MODEL_PRICES: dict[str, dict[str, float]] = {
    "deepseek-flash": {"input": 0.15, "output": 0.60, "cached": 0.003, "cache_write": 0.15},
    "deepseek-chat": {"input": 0.15, "output": 0.60, "cached": 0.003, "cache_write": 0.15},
    "deepseek-v4-flash": {"input": 0.13, "output": 0.27, "cached": 0.01, "cache_write": 0.13},
    "deepseek-v4-pro": {"input": 0.60, "output": 1.90, "cached": 0.03, "cache_write": 0.60},
    "qwen3.8-max": {"input": 2.00, "output": 6.00, "cached": 0.25, "cache_write": 2.50},
    "claude-sonnet-5": {"input": 2.00, "output": 10.00, "cached": 0.20, "cache_write": 2.50},
    "claude-sonnet-5-5": {"input": 2.00, "output": 10.00, "cached": 0.20, "cache_write": 2.50},
    "claude-haiku-4-5": {"input": 1.00, "output": 5.00, "cached": 0.10, "cache_write": 1.25},
    "claude-opus-5": {"input": 5.00, "output": 25.00, "cached": 0.50, "cache_write": 6.25},
    "claude-opus-5-5": {"input": 4.00, "output": 20.00, "cached": 0.20, "cache_write": 5.00},
    "kimi-k3": {"input": 3.00, "output": 15.00, "cached": 0.30, "cache_write": 3.00},
}


def price_for(model_id: str | None) -> dict[str, float] | None:
    name = (model_id or "").strip().lower()
    if not name:
        return None
    if name in DEFAULT_MODEL_PRICES:
        return DEFAULT_MODEL_PRICES[name]
    for key, price in DEFAULT_MODEL_PRICES.items():
        if name.startswith(key + "-") or name.startswith(key + ".") or name.startswith(key + ":"):
            return price
    return None


def resolve_price(
    model_id: str | None,
    custom_price: dict[str, Any] | None = None,
) -> dict[str, Any] | None:
    """Custom price wins; otherwise the built-in estimate; otherwise unknown."""
    return custom_price or price_for(model_id)


def estimate_cost(
    model_id: str | None,
    *,
    input_tokens: int,
    output_tokens: int,
    cached_tokens: int = 0,
    cache_write_tokens: int = 0,
    reasoning_tokens: int = 0,
    custom_price: dict[str, Any] | None = None,
) -> float | None:
    """Return the call cost, or None when no price is known (never a fake 0)."""
    price = resolve_price(model_id, custom_price)
    if not price:
        return None
    input_rate = float(price.get("input", price.get("input_per_mtok", 0)) or 0)
    output_rate = float(price.get("output", price.get("output_per_mtok", 0)) or 0)
    cached_rate = float(price.get("cached", price.get("cached_per_mtok", input_rate)) or 0)
    cache_write_rate = float(
        price.get("cache_write", price.get("cache_write_per_mtok", input_rate)) or 0
    )
    reasoning_rate = float(
        price.get("reasoning", price.get("reasoning_per_mtok", output_rate)) or 0
    )
    cached = max(0, int(cached_tokens))
    cache_write = max(0, int(cache_write_tokens))
    uncached = max(0, int(input_tokens))
    reasoning = max(0, min(output_tokens, int(reasoning_tokens)))
    plain_output = max(0, int(output_tokens) - reasoning)
    return (
        uncached * input_rate
        + cached * cached_rate
        + cache_write * cache_write_rate
        + plain_output * output_rate
        + reasoning * reasoning_rate
    ) / 1_000_000


__all__ = [
    "DEFAULT_MODEL_PRICES",
    "estimate_cost",
    "price_for",
    "resolve_price",
]
