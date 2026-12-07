"""Session drill-down consistency (FR-019)."""

from __future__ import annotations

from datetime import datetime, timedelta

from ledger_factory import record_fixed


def _session_row(row_id: str, minutes: int, model: str = "gpt-4o") -> dict:
    when = datetime(2026, 12, 7, 10, 0, 0) + timedelta(minutes=minutes)
    return {
        "id": row_id,
        "created_at": when.strftime("%Y-%m-%dT%H:%M:%S.%f"),
        "model_requested": model,
        "model_resolved": model,
        "provider": "openai",
        "account_name": "primary",
        "client_name": "Codex",
        "session_id": "session-1",
        "duration_ms": 1000,
        "input_tokens": 100,
        "output_tokens": 50,
        "cached_tokens": 1000,
        "cache_write_tokens": 20,
        "cost_usd": 0.01,
    }


async def test_model_drilldown_matches_ranking(usage_api) -> None:
    usage_api.log.import_session_usage(
        [_session_row("r1", 0), _session_row("r2", 3, model="claude-sonnet-5")]
    )

    full = (await usage_api.client.get("/api/model-control/usage/sessions")).json()
    ranking = {item["model"]: item["tokens"] for item in full["models"]}

    drilled = (
        await usage_api.client.get(
            "/api/model-control/usage/sessions", params={"model": "gpt-4o"}
        )
    ).json()

    assert drilled["summary"]["tokens"] == ranking["gpt-4o"]
    assert drilled["summary"]["sessions"] == 1


async def test_active_seconds_sum_matches_rows(usage_api) -> None:
    usage_api.log.import_session_usage(
        [_session_row("r1", 0), _session_row("r2", 3), _session_row("r3", 20)]
    )

    body = (await usage_api.client.get("/api/model-control/usage/sessions")).json()

    assert body["summary"]["active_seconds"] == 180
    assert body["sessions"][0]["active_seconds"] == 180
