"""CSV and empty-state contract through HTTP (FR-014..FR-017)."""

from __future__ import annotations

from datetime import datetime

from ledger_factory import record_fixed


async def test_csv_row_count_matches_request_total(usage_api) -> None:
    record_fixed(usage_api.log, client_name="Codex")
    record_fixed(
        usage_api.log,
        created_at=datetime(2026, 12, 7, 11, 0, 0),
        client_name="Claude Code",
    )

    page = (
        await usage_api.client.get(
            "/api/model-control/usage/requests", params={"agent": "Codex"}
        )
    ).json()
    csv_text = (
        await usage_api.client.get(
            "/api/model-control/usage.csv", params={"agent": "Codex"}
        )
    ).text

    assert page["total"] == 1
    assert len(csv_text.strip().splitlines()) == 2


async def test_empty_filter_returns_empty_payloads(usage_api) -> None:
    record_fixed(usage_api.log)

    page = (
        await usage_api.client.get(
            "/api/model-control/usage/requests",
            params={"start": "2020-01-01T00:00:00", "end": "2020-01-02T00:00:00"},
        )
    ).json()

    assert page["requests"] == []
    assert page["summary"]["requests"] == 0


async def test_sessions_tab_never_scans_inline(usage_api, monkeypatch) -> None:
    import agent_platform.session_metadata as metadata

    def boom(*args, **kwargs):
        raise AssertionError("usage/sessions must not scan on the request path")

    monkeypatch.setattr(metadata, "scan_session_metadata", boom)

    response = await usage_api.client.get("/api/model-control/usage/sessions")

    assert response.status_code == 200
    body = response.json()
    assert body["metadata_ready"] is False
    assert body["sessions"] == []
