"""Cross-surface token agreement (010 FR-001..FR-005, SC-001/SC-002)."""

from __future__ import annotations

import pytest

from ledger_factory import FIXED_TOTAL, record_fixed


SESSION_ROW = {
    "id": "session-row-1",
    "created_at": "2026-12-07T10:00:00.000000",
    "model_requested": "gpt-4o",
    "model_resolved": "gpt-4o",
    "provider": "openai",
    "account_name": "primary",
    "client_name": "Codex",
    "session_id": "11111111-1111-1111-1111-111111111111",
    "duration_ms": 1000,
    "input_tokens": 100,
    "output_tokens": 50,
    "cached_tokens": 1000,
    "cache_write_tokens": 20,
    "cost_usd": 0.01,
}


@pytest.fixture
def seeded(usage_api):
    record_fixed(usage_api.log, session_id="s-1")
    record_fixed(usage_api.log)
    usage_api.log.import_session_usage([dict(SESSION_ROW)])
    return usage_api


async def test_token_totals_agree_across_every_surface(seeded) -> None:
    client = seeded.client
    usage = (await client.get("/api/model-control/usage")).json()
    report = (await client.get("/api/model-control/usage/report")).json()
    requests = (await client.get("/api/model-control/usage/requests")).json()
    csv_lines = (await client.get("/api/model-control/usage.csv")).text.strip().splitlines()

    assert usage["requests"] == 3
    assert usage["input_tokens"] == 300
    assert usage["cached_tokens"] == 3000
    assert usage["cache_write_tokens"] == 60
    assert usage["total_tokens"] == FIXED_TOTAL * 3
    assert report["summary"]["total_tokens"] == usage["total_tokens"]
    assert requests["summary"]["total_tokens"] == usage["total_tokens"]
    assert len(csv_lines) == 4


async def test_session_summary_exposes_both_token_scopes(seeded) -> None:
    body = (
        await seeded.client.get(
            "/api/model-control/usage/sessions", params={"limit": 5}
        )
    ).json()

    assert body["summary"]["sessions"] == 1
    assert body["summary"]["tokens"] == 150  # input + output
    assert body["summary"]["total_tokens"] == FIXED_TOTAL
    assert body["summary"]["cache_write_tokens"] == 20
    assert body["daily"][0]["tokens"] == 150
    assert body["daily"][0]["total_tokens"] == FIXED_TOTAL


async def test_sessions_summary_counts_unpriced_requests(usage_api) -> None:
    usage_api.log.import_session_usage(
        [
            {
                **SESSION_ROW,
                "id": "unpriced-session-row",
                "model_resolved": "hy4-flash-free",
                "cost_usd": None,
            }
        ]
    )

    body = (
        await usage_api.client.get("/api/model-control/usage/sessions", params={"limit": 5})
    ).json()

    assert body["summary"]["unpriced_requests"] == 1
    assert body["summary"]["unpriced_models"] == 1


async def test_requests_summary_matches_report_summary(seeded) -> None:
    report = (await seeded.client.get("/api/model-control/usage/report")).json()["summary"]
    page = (await seeded.client.get("/api/model-control/usage/requests")).json()["summary"]

    assert page == report
