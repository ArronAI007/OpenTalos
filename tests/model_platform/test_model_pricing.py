from model_platform.pricing import estimate_cost, price_for


def test_default_price_estimates_common_models() -> None:
    assert price_for("deepseek-flash")
    assert price_for("claude-sonnet-5")
    cost = estimate_cost(
        "deepseek-flash",
        input_tokens=1_000_000,
        output_tokens=1_000_000,
        cached_tokens=500_000,
    )
    assert cost > 0
    assert cost < 1


def test_unknown_model_has_no_price() -> None:
    # None (not 0) keeps "unpriced" distinguishable from "priced, zero tokens".
    assert estimate_cost("unknown-model", input_tokens=1000, output_tokens=1000) is None


def test_resolve_price_prefers_custom_then_estimate() -> None:
    from model_platform.pricing import resolve_price

    custom = {"input": 1.0, "output": 2.0}
    assert resolve_price("gpt-4o", custom) is custom
    assert resolve_price("deepseek-flash", None)["input"] == 0.15
    assert resolve_price("unknown-model", None) is None


def test_priced_model_with_zero_tokens_costs_zero() -> None:
    assert estimate_cost("deepseek-flash", input_tokens=0, output_tokens=0) == 0.0
