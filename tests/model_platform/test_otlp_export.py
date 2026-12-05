import json
from pathlib import Path

import httpx
import pytest

from gateway.request_log import GatewayRequestLog
from model_platform.control_plane import ControlPlaneStore
from model_platform.otlp import build_otlp_payload, export_usage_otlp


def _seed(path: Path) -> tuple[ControlPlaneStore, GatewayRequestLog, dict]:
    control = ControlPlaneStore(path)
    usage = GatewayRequestLog(path)
    row = usage.start(
        model_requested="gpt-4o", stream=False, client=None, client_name="test"
    )
    usage.finish(
        row["id"],
        status="ok",
        model_resolved="gpt-4o",
        provider="openai",
        account_name="primary",
        duration_ms=12,
        input_tokens=100,
        output_tokens=20,
        cached_tokens=5,
        reasoning_tokens=3,
        context_window=128000,
        cost_usd=0.01,
        cost_currency="USD",
        error="secret should not be exported",
    )
    return control, usage, row


def test_build_otlp_payload_redacts_prompts_and_errors():
    payload = build_otlp_payload(
        [
            {
                "id": "req-1",
                "created_at": "2026-01-01T00:00:00",
                "model_requested": "gpt-4o",
                "status": "error",
                "input_tokens": 10,
                "output_tokens": 0,
                "total_tokens": 10,
                "duration_ms": 3,
                "error": "secret",
            }
        ]
    )
    record = payload["resourceLogs"][0]["scopeLogs"][0]["logRecords"][0]
    keys = {item["key"] for item in record["attributes"]}
    assert "error" not in keys
    assert "messages" not in keys
    assert "input_tokens" in keys
    assert record["severityText"] == "ERROR"


@pytest.mark.asyncio
async def test_export_sends_batches_and_marks_progress(tmp_path):
    control, usage, _row = _seed(tmp_path / "otel.db")
    control.update_otlp_settings(
        enabled=True,
        endpoint="https://collector.example/v1/logs",
        headers_json='{"X-Token":"abc"}',
        batch_size=1,
    )
    captured = []

    def handler(request: httpx.Request) -> httpx.Response:
        captured.append((request, json.loads(request.content)))
        return httpx.Response(200)

    result = await export_usage_otlp(
        control, usage, transport=httpx.MockTransport(handler)
    )
    assert result["exported"] == 1
    assert result["batches"] == 1
    assert captured[0][0].headers["x-token"] == "abc"
    record = captured[0][1]["resourceLogs"][0]["scopeLogs"][0]["logRecords"][0]
    attrs = {item["key"]: item["value"] for item in record["attributes"]}
    assert attrs["input_tokens"] == {"intValue": "100"}
    assert "error" not in attrs

    again = await export_usage_otlp(
        control, usage, transport=httpx.MockTransport(handler)
    )
    assert again["exported"] == 0
