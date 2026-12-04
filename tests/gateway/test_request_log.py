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
