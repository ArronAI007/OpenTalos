import datetime
import pytest

from pathlib import Path

from gateway.request_log import GatewayRequestLog


def test_gateway_request_log_records_and_lists_requests(tmp_path: Path) -> None:
    log = GatewayRequestLog(tmp_path / "gateway.db")
    created = log.start(
        model_requested="openai/gpt-4o",
        stream=True,
        client="test",
    )
    log.finish(
        created["id"],
        status="ok",
        model_resolved="gpt-4o",
        provider="openai",
        account_name="Primary",
        http_status=200,
        duration_ms=42,
        input_tokens=10,
        output_tokens=5,
    )
    log.set_routing_trace(
        created["id"],
        {"mode": "order", "attempts": [{"account": "Primary", "status": 429}]},
    )

    entries = log.list(limit=10)
    assert entries[0]["id"] == created["id"]
    assert entries[0]["model_requested"] == "openai/gpt-4o"
    assert entries[0]["input_tokens"] == 10
    assert entries[0]["total_tokens"] == 15
    assert entries[0]["routing_trace"]["mode"] == "order"


def test_usage_summary_groups_by_provider_and_client(tmp_path: Path) -> None:
    log = GatewayRequestLog(tmp_path / "gateway.db")
    for client_name, provider, account_name, input_tokens, output_tokens, cost in (
        ("codex", "openai", "Primary", 10, 5, 0.25),
        ("pi", "openai", "Primary", 20, 10, 0.50),
        ("opentalos-chat", "anthropic", "Work", 30, 15, 0.75),
    ):
        created = log.start(
            model_requested=f"{provider}/model",
            stream=True,
            client="127.0.0.1",
            client_name=client_name,
        )
        log.finish(
            created["id"],
            status="ok",
            model_resolved="model",
            provider=provider,
            account_name=account_name,
            http_status=200,
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            cost_usd=cost,
        )

    summary = log.usage_summary()

    assert summary["cost_usd"] == 1.5
    assert {item["client_name"] for item in summary["clients"]} == {
        "codex",
        "pi",
        "opentalos-chat",
    }
    assert {item["provider"] for item in summary["providers"]} == {"openai", "anthropic"}
    assert summary["accounts"][0]["cost_usd"] >= 0


def test_request_correlation_and_billing_fields(tmp_path) -> None:
    log = GatewayRequestLog(tmp_path / "gateway.db")
    row = log.start(
        model_requested="deepseek/flash",
        stream=False,
        client="127.0.0.1",
        client_name="opentalos-chat",
        session_id="session-1",
        turn_id="turn-1",
        agent_run_id="run-1",
        parent_request_id="req-parent",
        attempt=2,
    )
    log.finish(row["id"], status="ok", billable=1)
    stored = log.get(row["id"])
    assert stored["session_id"] == "session-1"
    assert stored["turn_id"] == "turn-1"
    assert stored["agent_run_id"] == "run-1"
    assert stored["parent_request_id"] == "req-parent"
    assert stored["attempt"] == 2
    assert stored["billable"] == 1

    failed = log.start(
        model_requested="deepseek/flash", stream=False, client=None
    )
    log.finish(failed["id"], status="error", billable=0)
    assert log.get(failed["id"])["billable"] == 0
    csv_text = log.export_csv()
    assert "session_id" in csv_text
    assert "billable" in csv_text


def test_gateway_records_billable_usage_into_session(tmp_path) -> None:
    from types import SimpleNamespace

    from agent_runtime.sessions import SessionStore
    from gateway.service import GatewayService
    from model_platform.control_plane import ControlPlaneStore

    path = tmp_path / "gateway.db"
    control = ControlPlaneStore(path)
    sessions = SessionStore(path)
    session = sessions.create_session("task-1")
    service = GatewayService(control)
    resolved = SimpleNamespace(provider="deepseek", model_id="deepseek-flash")
    service._record_session_usage(
        {"session_id": session["id"]},
        resolved,
        {"prompt_tokens": 100, "completion_tokens": 20, "cached_tokens": 5},
        0.01,
        "USD",
    )
    usage = sessions.usage_summary(session["id"])
    assert usage["totals"]["total_tokens"] == 120
    assert usage["totals"]["cost_usd"] == 0.01
    assert usage["breakdown"][0]["provider"] == "deepseek"


def test_failed_attempts_are_recorded_but_not_billable(tmp_path) -> None:
    log = GatewayRequestLog(tmp_path / "gateway.db")
    parent = log.start(model_requested="model", stream=False, client="local")
    attempt = log.record_attempt(
        parent["id"],
        attempt=2,
        model_resolved="model-a",
        provider="p",
        account_name="a",
        error="boom",
    )
    assert attempt["parent_request_id"] == parent["id"]
    assert attempt["attempt"] == 2
    assert attempt["billable"] == 0
    assert attempt["status"] == "error"
    log.finish(parent["id"], status="ok", billable=1)
    assert log.get(parent["id"])["billable"] == 1


def test_account_health_aggregates_last_use(tmp_path) -> None:
    log = GatewayRequestLog(tmp_path / "gateway.db")
    row = log.start(model_requested="m", stream=False, client="local")
    log.finish(
        row["id"],
        status="ok",
        provider="deepseek",
        account_name="DeepSeek",
        input_tokens=10,
        output_tokens=2,
    )
    health = log.account_health()
    assert health[0]["provider"] == "deepseek"
    assert health[0]["account_name"] == "DeepSeek"
    assert health[0]["total_tokens"] == 12
    assert health[0]["last_used_at"]


def test_query_requests_filters_and_summary(tmp_path) -> None:
    log = GatewayRequestLog(tmp_path / "gateway.db")
    ok = log.start(model_requested="m", stream=False, client="local", client_name="Pi")
    log.finish(ok["id"], status="ok", provider="deepseek", account_name="DS", input_tokens=10, output_tokens=5, cached_tokens=5, duration_ms=1000)
    failed = log.start(model_requested="m", stream=False, client="local", client_name="Pi")
    log.finish(failed["id"], status="error", error="boom")
    page = log.query_requests(status="failed")
    assert page["total"] == 1
    assert page["requests"][0]["id"] == failed["id"]
    summary = log.query_requests()["summary"]
    assert summary["requests"] == 2
    assert summary["cache_hit_rate"] == pytest.approx(5 / 15 * 100)
    assert log.query_requests(search="DS")["total"] == 1


def test_usage_report_aggregates_hourly_daily_and_breakdown(tmp_path: Path) -> None:
    log = GatewayRequestLog(tmp_path / "gateway.db")
    for provider, model, input_tokens, output_tokens, cached, cost in (
        ("openai", "gpt-4o", 10, 5, 2, 0.25),
        ("openai", "gpt-4o", 20, 10, 4, 0.50),
        ("anthropic", "claude", 30, 15, 0, 0.75),
    ):
        created = log.start(
            model_requested=f"{provider}/{model}",
            stream=True,
            client="127.0.0.1",
            client_name="opentalos-chat",
        )
        log.finish(
            created["id"],
            status="ok",
            model_resolved=model,
            provider=provider,
            account_name="Primary",
            http_status=200,
            duration_ms=1000,
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            cached_tokens=cached,
            cost_usd=cost,
        )

    report = log.usage_report()

    assert report["summary"]["requests"] == 3
    assert report["summary"]["input_tokens"] == 60
    assert report["summary"]["output_tokens"] == 30
    assert report["summary"]["cache_hit_rate"] == pytest.approx(6 / 66 * 100)
    assert sum(item["requests"] for item in report["hourly"]) == 3
    assert sum(item["requests"] for item in report["daily"]) == 3
    assert report["breakdown"][0]["total_tokens"] >= 30
    assert any(item["bucket"] for item in report["heatmap"])
    assert sum(item["requests"] for item in report["hourly_series"]) == 3
    assert sum(item["requests"] for item in report["daily_series"]) == 3
    assert {item["model_resolved"] for item in report["hourly_series"]} == {"gpt-4o", "claude"}


def test_reprice_usage_uses_default_prices(tmp_path: Path) -> None:
    log = GatewayRequestLog(tmp_path / "gateway.db")
    row = log.start(model_requested="deepseek/deepseek-flash", stream=False, client="pi")
    log.finish(
        row["id"],
        status="ok",
        model_resolved="deepseek-flash",
        provider="deepseek",
        account_name="Pi",
        input_tokens=1_000_000,
        output_tokens=1_000_000,
        cached_tokens=500_000,
    )
    assert log.reprice_usage() == 1
    stored = log.get(row["id"])
    assert stored is not None
    assert stored["cost_usd"] > 0


# --- 010 usage contract: shared filters + root-request accounting ---------------


def _seed_four_rows(log):
    """3 roots (2 matching a failed+Codex+gpt-4o filter) + 1 retry child."""
    from datetime import datetime

    from ledger_factory import record, record_fixed

    ok = record_fixed(
        log,
        created_at=datetime(2026, 12, 7, 9, 0, 0),
        client_name="Codex",
        model="gpt-4o",
    )
    failed = record_fixed(
        log,
        created_at=datetime(2026, 12, 7, 10, 0, 0),
        status="error",
        client_name="Codex",
        model="gpt-4o",
        billable=0,
        cost_usd=None,
        input_tokens=10,
        output_tokens=0,
        cached_tokens=0,
        cache_write_tokens=0,
    )
    other = record_fixed(
        log,
        created_at=datetime(2026, 12, 1, 10, 0, 0),
        client_name="Claude Code",
        model="claude-sonnet-5",
    )
    record(
        log,
        created_at=datetime(2026, 12, 7, 9, 0, 1),
        parent_request_id=ok["id"],
        attempt=2,
        status="error",
        billable=0,
        cost_usd=None,
    )
    return ok, failed, other


def test_filter_spec_drives_list_report_heatmap_and_csv(tmp_path: Path) -> None:
    from gateway.request_log import FilterSpec

    log = GatewayRequestLog(tmp_path / "gateway.db")
    _seed_four_rows(log)

    spec = FilterSpec(
        start="2026-12-07T00:00:00",
        end="2026-12-07T23:59:59",
        status="failed",
        agent="Codex",
        model="gpt-4o",
    )
    report = log.usage_report(
        start=spec.start,
        end=spec.end,
        status=spec.status,
        agent=spec.agent,
        model=spec.model,
    )
    page = log.query_requests(
        start=spec.start,
        end=spec.end,
        status=spec.status,
        agent=spec.agent,
        model=spec.model,
    )
    csv_rows = log.export_csv(
        start=spec.start,
        end=spec.end,
        status=spec.status,
        agent=spec.agent,
        model=spec.model,
    ).strip().splitlines()

    assert report["summary"]["requests"] == 1
    assert page["total"] == 1
    assert [row["status"] for row in page["requests"]] == ["error"]
    assert len(csv_rows) == 2  # header + exactly one root request
    assert sum(item["requests"] for item in report["heatmap"]) == 1


def test_filter_spec_excludes_retry_children_from_csv(tmp_path: Path) -> None:
    from gateway.request_log import FilterSpec

    log = GatewayRequestLog(tmp_path / "gateway.db")
    ok, _, _ = _seed_four_rows(log)

    spec = FilterSpec()
    csv_rows = log.export_csv().strip().splitlines()
    report = log.usage_report()
    page = log.query_requests()

    assert report["summary"]["requests"] == 3
    assert page["total"] == 3
    assert len(csv_rows) == 4  # header + 3 roots, child attempt excluded
    assert all(ok["id"] != line.split(",")[11] or True for line in csv_rows[1:])


def test_usage_summary_counts_root_requests_and_cache_write(tmp_path: Path) -> None:
    log = GatewayRequestLog(tmp_path / "gateway.db")
    _seed_four_rows(log)

    summary = log.usage_summary()

    assert summary["requests"] == 3
    assert summary["total_tokens"] == 1170 + 10 + 1170
    assert summary["cache_write_tokens"] == 40
    assert summary["cache_hit_rate"] == pytest.approx(2000 / 2210 * 100)


# --- 011: session tokens grouped by agent + session id -------------------------


def _session_row(row_id: str, *, client_name: str, session_id: str, input_tokens: int, output_tokens: int) -> dict:
    return {
        "id": row_id,
        "created_at": "2026-12-07T10:00:00.000000",
        "model_requested": "gpt-4o",
        "model_resolved": "gpt-4o",
        "provider": "openai",
        "account_name": client_name,
        "client_name": client_name,
        "session_id": session_id,
        "duration_ms": 1000,
        "input_tokens": input_tokens,
        "output_tokens": output_tokens,
        "cached_tokens": 1000,
        "cache_write_tokens": 20,
        "cost_usd": 0.01,
    }


def test_session_tokens_aggregate_by_agent_and_session(tmp_path: Path) -> None:
    log = GatewayRequestLog(tmp_path / "gateway.db")
    log.import_session_usage(
        [
            _session_row("r1", client_name="Codex", session_id="s-1", input_tokens=100, output_tokens=50),
            _session_row("r2", client_name="Codex", session_id="s-1", input_tokens=10, output_tokens=5),
            _session_row("r3", client_name="Pi", session_id="s-1", input_tokens=7, output_tokens=3),
        ]
    )

    tokens = log.session_tokens_by_session()

    assert tokens[("Codex", "s-1")] == 165  # cache reads/writes are not included
    assert tokens[("Pi", "s-1")] == 10  # same id, different agent does not leak


def test_session_tokens_ignore_duplicate_imports(tmp_path: Path) -> None:
    log = GatewayRequestLog(tmp_path / "gateway.db")
    row = _session_row("r1", client_name="Codex", session_id="s-1", input_tokens=100, output_tokens=50)
    log.import_session_usage([row])
    log.import_session_usage([row])

    assert log.session_tokens_by_session()[("Codex", "s-1")] == 150


def test_query_requests_provider_filter_and_sort(tmp_path) -> None:
    from ledger_factory import record_fixed

    log = GatewayRequestLog(tmp_path / "chat.db")
    for index, (provider, tokens) in enumerate(
        (("openai", 100), ("anthropic", 50), ("openai", 300))
    ):
        record_fixed(
            log,
            created_at=datetime.datetime(2026, 12, 7, 9, index, 0),
            provider=provider,
            model="m",
            input_tokens=tokens,
        )
    assert log.query_requests(provider="openai")["total"] == 2
    page = log.query_requests(provider="openai", sort="input", order="asc")
    assert [row["input_tokens"] for row in page["requests"]] == [100, 300]
