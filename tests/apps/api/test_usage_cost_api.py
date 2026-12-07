"""Unpriced/repricing behaviour through the HTTP surface (FR-011..FR-013)."""

from __future__ import annotations

from ledger_factory import record_fixed


async def test_unpriced_rows_are_explicit_and_counted(usage_api) -> None:
    record_fixed(usage_api.log, cost_usd=None, model="gpt-4o")

    page = (
        await usage_api.client.get("/api/model-control/usage/requests")
    ).json()
    row = page["requests"][0]

    assert row["cost_usd"] is None
    assert row["unpriced"] is True
    assert page["summary"]["unpriced_requests"] == 1


async def test_deleting_a_price_makes_history_unpriced(usage_api) -> None:
    record_fixed(usage_api.log, cost_usd=0.5, model="gpt-4o")
    await usage_api.client.put(
        "/api/model-control/prices",
        json={
            "model_id": "gpt-4o",
            "input_per_mtok": 2.0,
            "output_per_mtok": 10.0,
        },
    )
    priced = (
        await usage_api.client.get("/api/model-control/usage/requests")
    ).json()["requests"][0]
    assert priced["cost_usd"] is not None

    await usage_api.client.delete(
        "/api/model-control/prices", params={"model_id": "gpt-4o"}
    )

    after = (
        await usage_api.client.get("/api/model-control/usage/requests")
    ).json()["requests"][0]
    assert after["cost_usd"] is None
    assert after["unpriced"] is True
