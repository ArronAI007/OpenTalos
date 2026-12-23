"""Every surface must describe the same set of requests (FR-014..FR-017)."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path

from gateway.request_log import GatewayRequestLog

from ledger_factory import record, record_fixed


def _seed(log: GatewayRequestLog) -> None:
    record_fixed(
        log,
        created_at=datetime(2026, 12, 7, 9, 0, 0),
        client_name="Codex",
        model="gpt-4o",
    )
    record_fixed(
        log,
        created_at=datetime(2026, 12, 7, 10, 0, 0),
        client_name="Claude Code",
        model="claude-sonnet-5",
        provider="anthropic",
        account_name="secondary",
    )
    record_fixed(
        log,
        created_at=datetime(2026, 12, 1, 10, 0, 0),
        client_name="Codex",
        model="gpt-4o",
    )


def test_filters_apply_to_every_report_section(tmp_path: Path) -> None:
    log = GatewayRequestLog(tmp_path / "gateway.db")
    _seed(log)

    report = log.usage_report(
        start="2026-12-07T00:00:00",
        end="2026-12-07T23:59:59",
        agent="Codex",
    )

    assert report["summary"]["requests"] == 1
    assert sum(item["requests"] for item in report["daily"]) == 1
    assert sum(item["requests"] for item in report["hourly"]) == 1
    # Heatmap has a fixed 370-day axis (FR-014 exception); it still filters by agent.
    assert sum(item["requests"] for item in report["heatmap"]) == 2
    assert sum(item["requests"] for item in report["breakdown"]) == 1
    assert all(
        row["client_name"] == "Codex" for row in report["daily_series"]
    )


def test_heatmap_ignores_time_range_but_keeps_other_filters(tmp_path: Path) -> None:
    log = GatewayRequestLog(tmp_path / "gateway.db")
    _seed(log)

    report = log.usage_report(
        start="2026-12-07T00:00:00",
        end="2026-12-07T23:59:59",
        agent="Claude Code",
    )

    assert report["summary"]["requests"] == 1
    assert sum(item["requests"] for item in report["heatmap"]) == 1


def test_csv_matches_filtered_root_rows(tmp_path: Path) -> None:
    log = GatewayRequestLog(tmp_path / "gateway.db")
    _seed(log)

    csv_lines = log.export_csv(
        start="2026-12-07T00:00:00",
        status="ok",
        agent="Codex",
    ).strip().splitlines()

    assert len(csv_lines) == 2
    assert ",Codex," in csv_lines[1]


def test_csv_honours_provider_account_and_client(tmp_path: Path) -> None:
    log = GatewayRequestLog(tmp_path / "gateway.db")
    _seed(log)

    assert len(log.export_csv(provider="anthropic").strip().splitlines()) == 2
    assert len(log.export_csv(account_name="secondary").strip().splitlines()) == 2
    assert len(log.export_csv(client_name="Claude Code").strip().splitlines()) == 2
    assert len(log.export_csv(provider="missing").strip().splitlines()) == 1


def test_empty_filter_range_returns_no_rows(tmp_path: Path) -> None:
    log = GatewayRequestLog(tmp_path / "gateway.db")
    _seed(log)

    page = log.query_requests(start="2020-01-01T00:00:00", end="2020-01-02T00:00:00")
    report = log.usage_report(start="2020-01-01T00:00:00", end="2020-01-02T00:00:00")

    assert page["total"] == 0
    assert page["requests"] == []
    assert report["summary"]["requests"] == 0
    assert report["daily"] == []
    assert report["breakdown"] == []


def test_csv_matches_the_csv_module_for_awkward_values(tmp_path: Path) -> None:
    import csv
    import io

    log = GatewayRequestLog(tmp_path / "gateway.db")
    row = record_fixed(
        log,
        cost_usd=None,
        input_tokens=1,
        output_tokens=2,
        cached_tokens=3,
        cache_write_tokens=4,
    )
    with log._connect() as connection:
        connection.execute(
            "UPDATE gateway_requests SET error = ?, model_resolved = ? WHERE id = ?",
            ('boom, "quoted"\nline2', "weird,model", row["id"]),
        )

    text = log.export_csv()
    reference = io.StringIO()
    writer = csv.writer(reference)
    writer.writerow(log.CSV_COLUMNS)
    writer.writerow(
        [
            row["id"], row["created_at"], row["finished_at"], "gpt-4o", "weird,model",
            "openai", "primary", "Codex", None, None, None, None, 1, 1, 1,
            "ok", 200, 1000, None, None, 1, 2, 3, 4, 0, "gateway", None, 10,
            None, "USD", 'boom, "quoted"\nline2', None, 0, None, None,
        ]
    )

    assert text == reference.getvalue()


def test_provider_filter_applies_to_report_sessions_and_context(tmp_path: Path) -> None:
    from ledger_factory import record_fixed

    log = GatewayRequestLog(tmp_path / "gateway.db")
    for index, provider in enumerate(("openai", "anthropic")):
        record_fixed(
            log,
            created_at=datetime(2026, 12, 7, 9 + index, 0, 0),
            provider=provider,
            model="m",
            client_name="Pi",
            session_id=f"s{index}",
        )
    with log._connect() as connection:
        connection.execute("UPDATE gateway_requests SET source = 'session'")
    report = log.usage_report(provider="openai")
    assert report["summary"]["requests"] == 1
    sessions = log.session_usage_report(provider="openai")
    assert len(sessions["session_rows"]) == 1
    context = log.context_usage(provider="anthropic")
    assert len(context) == 1
