"""Threshold-based usage alerts with SQLite-backed deduplication."""

from __future__ import annotations

import datetime
import json
from typing import Any

import httpx

from agent_runtime.events import SessionEventStore
from gateway.request_log import GatewayRequestLog
from model_platform.app_settings import AppSettingsStore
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

    day_start = int(AppSettingsStore(control).get().get("day_start", 0))
    start = current.replace(hour=day_start, minute=0, second=0, microsecond=0)
    if current < start:
        start -= datetime.timedelta(days=1)
    totals = usage.usage_totals(start=start.strftime("%Y-%m-%dT%H:%M:%S"))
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

    balance_threshold = settings.get("balance_threshold")
    if balance_threshold is not None:
        for quota in control.latest_quota_snapshots():
            if not str(quota.get("window_name", "")).startswith("balance"):
                continue
            remaining = float(quota.get("remaining") or 0)
            if remaining > float(balance_threshold):
                continue
            alert = control.create_usage_alert(
                dedupe_key=f"balance:{quota['id']}",
                severity="critical" if remaining <= 0 else "warning",
                message=(
                    f"{quota['account_id']} 余额 {remaining} {quota['unit']}"
                    f" 低于阈值 {float(balance_threshold)} {quota['unit']}"
                ),
            )
            if alert:
                created.append(alert)

    if settings.get("reset_reminder"):
        for quota in control.latest_quota_snapshots():
            reset_at = quota.get("reset_at")
            if not reset_at:
                continue
            try:
                reset = datetime.datetime.fromisoformat(str(reset_at).replace("Z", "+00:00"))
            except ValueError:
                continue
            if reset.tzinfo is None:
                reset = reset.replace(tzinfo=datetime.timezone.utc)
            lead_hours = int(settings.get("reset_hours") or 24)
            if reset - current > datetime.timedelta(hours=lead_hours) or reset < current:
                continue
            alert = control.create_usage_alert(
                dedupe_key=f"reset:{quota['id']}",
                severity="info",
                message=f"{quota['account_id']} 的 {quota['window_name']} 将在 {lead_hours} 小时内重置",
            )
            if alert:
                created.append(alert)
            limit = float(quota.get("limit_value") or 0)
            remaining = float(quota.get("remaining") or 0)
            if limit > 0 and remaining / limit >= 0.7:
                reset_day = str(reset_at)[:10]
                alert = control.create_usage_alert(
                    dedupe_key=f"unused:{quota['id']}:{reset_day}",
                    severity="warning",
                    message=(
                        f"{quota['account_id']} 的 {quota['window_name']} 将在 "
                        f"{lead_hours} 小时内重置，仍有 {remaining / limit * 100:.0f}% 未使用"
                    ),
                )
                if alert:
                    created.append(alert)

    if settings.get("task_done_reminder"):
        delay = int(settings.get("task_done_delay_minutes") or 0)
        since = (current - datetime.timedelta(days=1)).isoformat()
        for row in SessionEventStore(control.path).recent_completed_sessions(since):
            try:
                completed = datetime.datetime.fromisoformat(
                    str(row["created_at"]).replace("Z", "+00:00")
                )
                if completed.tzinfo is None:
                    completed = completed.replace(tzinfo=datetime.timezone.utc)
                if current - completed < datetime.timedelta(minutes=delay):
                    continue
            except ValueError:
                pass
            alert = control.create_usage_alert(
                dedupe_key=f"task-done:{row['session_id']}",
                severity="info",
                message=f"Session {row['session_id'][:12]} 已完成",
            )
            if alert:
                created.append(alert)

    webhook_url = settings.get("webhook_url")
    if created:
        text = "\n".join(item["message"] for item in created)
        payload = {"text": text, "source": "opentalos", "alerts": created}
        channels = _channels(settings.get("channels_json"))
        try:
            client = webhook_client
            own_client = client is None
            if client is None:
                client = httpx.AsyncClient(timeout=5)
            try:
                if webhook_url:
                    await client.post(webhook_url, json=payload)
                await _send_channels(client, channels, text)
            finally:
                if own_client:
                    await client.aclose()
        except Exception:
            pass
    return created


def _channels(raw: Any) -> dict[str, str]:
    try:
        value = json.loads(raw or "{}")
    except (TypeError, ValueError):
        return {}
    return {str(key): str(item) for key, item in value.items() if item} if isinstance(value, dict) else {}


async def _send_channels(client: httpx.AsyncClient, channels: dict[str, str], text: str) -> None:
    if channels.get("bark_url"):
        await client.post(channels["bark_url"], json={"title": "OpenTalos", "body": text})
    if channels.get("telegram_bot_token") and channels.get("telegram_chat_id"):
        await client.post(
            f"https://api.telegram.org/bot{channels['telegram_bot_token']}/sendMessage",
            json={"chat_id": channels["telegram_chat_id"], "text": text},
        )
    if channels.get("discord_webhook"):
        await client.post(channels["discord_webhook"], json={"content": text})
    if channels.get("pushover_token") and channels.get("pushover_user"):
        await client.post(
            "https://api.pushover.net/1/messages.json",
            data={"token": channels["pushover_token"], "user": channels["pushover_user"], "message": text},
        )
    if channels.get("dingtalk_webhook"):
        await client.post(channels["dingtalk_webhook"], json={"msgtype": "text", "text": {"content": text}})
    if channels.get("serverchan_key"):
        await client.post(
            f"https://sctapi.ftqq.com/{channels['serverchan_key']}.send",
            data={"title": "OpenTalos", "desp": text},
        )
