"""Minimal OTLP/HTTP JSON log exporter for gateway usage records.

Only request metadata is exported.  Prompts, completions, routing traces, error
messages, and credentials are intentionally omitted.
"""

from __future__ import annotations

import asyncio
import datetime
import json
from typing import Any

import httpx

from gateway.request_log import GatewayRequestLog
from model_platform.app_settings import AppSettingsStore
from model_platform.control_plane import ControlPlaneStore


def _attr(key: str, value: Any) -> dict[str, Any]:
    if isinstance(value, bool):
        return {"key": key, "value": {"boolValue": value}}
    if isinstance(value, int):
        return {"key": key, "value": {"intValue": str(value)}}
    if isinstance(value, float):
        return {"key": key, "value": {"doubleValue": value}}
    return {"key": key, "value": {"stringValue": "" if value is None else str(value)}}


def _nanos(timestamp: str) -> str:
    try:
        value = datetime.datetime.fromisoformat(timestamp)
        return str(int(value.timestamp() * 1_000_000_000))
    except (TypeError, ValueError):
        return "0"


def build_otlp_payload(rows: list[dict[str, Any]]) -> dict[str, Any]:
    records = []
    for row in rows:
        attributes = [
            _attr("request_id", row.get("id")),
            _attr("requested_model", row.get("model_requested")),
            _attr("resolved_model", row.get("model_resolved")),
            _attr("provider", row.get("provider")),
            _attr("account_name", row.get("account_name")),
            _attr("client_name", row.get("client_name")),
            _attr("protocol", row.get("protocol")),
            _attr("status", row.get("status")),
            _attr("stream", bool(row.get("stream"))),
            _attr("input_tokens", int(row.get("input_tokens") or 0)),
            _attr("output_tokens", int(row.get("output_tokens") or 0)),
            _attr("cached_tokens", int(row.get("cached_tokens") or 0)),
            _attr("reasoning_tokens", int(row.get("reasoning_tokens") or 0)),
            _attr("total_tokens", int(row.get("total_tokens") or 0)),
            _attr("cost_usd", float(row.get("cost_usd") or 0)),
            _attr("cost_currency", row.get("cost_currency") or "USD"),
            _attr("duration_ms", row.get("duration_ms")),
            _attr("context_window", row.get("context_window")),
        ]
        records.append(
            {
                "timeUnixNano": _nanos(row.get("created_at", "")),
                "severityText": "ERROR" if row.get("status") != "ok" else "INFO",
                "body": {"stringValue": "gateway request"},
                "attributes": [item for item in attributes if item["value"]],
            }
        )
    return {
        "resourceLogs": [
            {
                "resource": {
                    "attributes": [
                        _attr("service.name", "opentalos-gateway"),
                        _attr("service.version", "0.1.0"),
                    ]
                },
                "scopeLogs": [
                    {
                        "scope": {"name": "opentalos.usage", "version": "0.1.0"},
                        "logRecords": records,
                    }
                ],
            }
        ]
    }


async def export_usage_otlp(
    control: ControlPlaneStore,
    usage: GatewayRequestLog,
    *,
    since: str | None = None,
    transport: httpx.AsyncBaseTransport | None = None,
) -> dict[str, Any]:
    settings = control.get_otlp_settings()
    endpoint = str(settings.get("endpoint") or "").strip()
    if not endpoint:
        raise ValueError("OTLP endpoint is not configured")
    if not settings.get("enabled"):
        raise ValueError("OTLP export is disabled")
    if since is None:
        since = settings.get("last_export_at") or (
            datetime.datetime.now(datetime.timezone.utc)
            - datetime.timedelta(hours=24)
        ).isoformat()
    rows = usage.list_since(since)
    if not rows:
        return {"exported": 0, "batches": 0, "since": since}

    try:
        headers = json.loads(settings.get("headers_json") or "{}")
    except json.JSONDecodeError as error:
        raise ValueError("OTLP headers must be valid JSON") from error
    headers = {str(key): str(value) for key, value in headers.items()}
    headers.setdefault("Content-Type", "application/json")
    batch_size = max(1, min(int(settings.get("batch_size") or 100), 1000))
    batches = 0
    exported = 0
    client_kwargs: dict[str, Any] = {"timeout": 15}
    if transport is not None:
        client_kwargs["transport"] = transport
    proxy = AppSettingsStore(control).effective_proxy()
    if proxy:
        client_kwargs["proxy"] = proxy
    async with httpx.AsyncClient(**client_kwargs) as client:
        for offset in range(0, len(rows), batch_size):
            payload = build_otlp_payload(rows[offset : offset + batch_size])
            for attempt in range(3):
                try:
                    response = await client.post(endpoint, json=payload, headers=headers)
                    if response.status_code < 400:
                        break
                    if response.status_code < 500 or attempt == 2:
                        raise ValueError(
                            f"OTLP endpoint returned {response.status_code}"
                        )
                except (httpx.TransportError, ValueError):
                    if attempt == 2:
                        raise
                    await asyncio.sleep(0.25 * (attempt + 1))
            batches += 1
            exported += len(payload["resourceLogs"][0]["scopeLogs"][0]["logRecords"])
    control.mark_otlp_exported(rows[-1]["created_at"])
    return {"exported": exported, "batches": batches, "since": since}
