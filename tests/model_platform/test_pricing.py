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


def test_unknown_model_is_zero() -> None:
    assert estimate_cost("unknown-model", input_tokens=1000, output_tokens=1000) == 0
