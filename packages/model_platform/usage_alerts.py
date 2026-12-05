"""Threshold-based usage alerts with SQLite-backed deduplication."""

from __future__ import annotations

import datetime
from typing import Any

import httpx

from gateway.request_log import GatewayRequestLog
from model_platform.control_plane import ControlPlaneStore


async def check_usage_alerts(
    control: ControlPlaneStore,
    usage: GatewayRequestLog,
    *,
    now: datetime.datetime | None = None,
    webhook_client: httpx.AsyncClient | None = None,
) -> list[dict[str, Any]]:
    settings = control.get_alert_settings()
    if not settings.get("enabled"):
        return []
    current = now or datetime.datetime.now(datetime.timezone.utc)
    day = current.date().isoformat()
    created: list[dict[str, Any]] = []

    totals = usage.usage_totals(start=f"{day}T00:00:00")
    daily_cost = settings.get("daily_cost")
    if daily_cost is not None and totals["cost_usd"] >= float(daily_cost):
        alert = control.create_usage_alert(
            dedupe_key=f"daily-cost:{day}",
            severity="warning",
            message=(
                f"今日成本 {totals['cost_usd']:.4f} 已达到阈值 "
                f"{float(daily_cost):.4f}"
            ),
        )
        if alert:
            created.append(alert)

    daily_tokens = settings.get("daily_tokens")
    if daily_tokens is not None and totals["total_tokens"] >= int(daily_tokens):
        alert = control.create_usage_alert(
            dedupe_key=f"daily-tokens:{day}",
            severity="warning",
            message=(
                f"今日 token {totals['total_tokens']} 已达到阈值 "
                f"{int(daily_tokens)}"
            ),
        )
        if alert:
            created.append(alert)

    percent_threshold = settings.get("quota_percent")
    if percent_threshold is not None:
        accounts = {item["id"]: item for item in control.list_accounts()}
        for quota in control.latest_quota_snapshots():
            limit = float(quota.get("limit_value") or 0)
            if limit <= 0:
                continue
            percent = (float(quota["remaining"]) / limit) * 100
            if percent > float(percent_threshold):
                continue
            account = accounts.get(quota["account_id"])
            name = account["name"] if account else quota["account_id"]
            alert = control.create_usage_alert(
                dedupe_key=f"quota:{quota['id']}",
                severity="critical" if percent <= 0 else "warning",
                message=(
                    f"{name} 的 {quota['window_name']} 剩余 {percent:.1f}%"
                    f"（{quota['remaining']}/{quota['limit_value']} {quota['unit']}）"
                ),
            )
            if alert:
                created.append(alert)

    webhook_url = settings.get("webhook_url")
    if created and webhook_url:
        payload = {
            "text": "\n".join(item["message"] for item in created),
            "source": "opentalos",
            "alerts": created,
        }
        try:
            if webhook_client is not None:
                await webhook_client.post(webhook_url, json=payload, timeout=5)
            else:
                async with httpx.AsyncClient(timeout=5) as client:
                    await client.post(webhook_url, json=payload)
        except Exception:
            # Alert delivery must never break the checker or request path.
            pass
    return created
