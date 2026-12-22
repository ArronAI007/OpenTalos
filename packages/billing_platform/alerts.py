"""Tenant budgets, deduplicated alerts and notification channels (017 US6)."""

from __future__ import annotations

import ipaddress
import json
import re
import threading
import uuid
from typing import Any, Callable
from urllib.parse import urlparse

import httpx

from billing_platform.auth import BillingError
from billing_platform.store import BillingStore, now
from billing_platform.wallet import period_id_for

_CREDENTIAL_URL = re.compile(r"://[^/@\s]+@")
_CREDENTIAL_KV = re.compile(r"(?i)(password|passphrase|token|secret|authorization)\s*[=:]\s*\S+")


def scrub_alert_text(text: Any) -> str:
    cleaned = _CREDENTIAL_URL.sub("://***@", str(text or ""))
    cleaned = _CREDENTIAL_KV.sub(r"\1=***", cleaned)
    return cleaned[:200]


def _private_host(host: str) -> bool:
    if host in {"localhost", "127.0.0.1", "::1"}:
        return True
    try:
        address = ipaddress.ip_address(host)
        return address.is_private or address.is_loopback or address.is_link_local
    except ValueError:
        return False


class AlertService:
    def __init__(
        self,
        store: BillingStore,
        *,
        notifier: Callable[[str, str], Any] | None = None,
        webhook_sender: Callable[[str, dict[str, Any]], Any] | None = None,
    ) -> None:
        self.store = store
        self._notifier = notifier
        self._webhook_sender = webhook_sender
        self._webhook_threads: list[threading.Thread] = []

    def _tz(self) -> str:
        return str(self.store.config().get("billing_timezone") or "")

    def get_rule(self, tenant_id: str) -> dict[str, Any]:
        with self.store._connect() as connection:
            row = connection.execute(
                "SELECT * FROM tenant_budget_rules WHERE tenant_id = ?", (tenant_id,)
            ).fetchone()
        if row is None:
            return {
                "tenant_id": tenant_id, "monthly_soft_micros": None, "hard_limit_micros": None,
                "low_balance_micros": None, "channels": ["inbox"], "webhook_url": None,
                "enabled": True, "last_period_start": None, "triggered": {},
            }
        payload = dict(row)
        for field in ("channels", "triggered"):
            try:
                payload[field] = json.loads(payload[field] or "{}")
            except (TypeError, json.JSONDecodeError):
                payload[field] = [] if field == "channels" else {}
        payload["enabled"] = bool(payload["enabled"])
        return payload

    def set_rule(self, tenant_id: str, data: dict[str, Any], actor_member_id: str | None = None) -> dict[str, Any]:
        def optional_amount(value: Any, field: str) -> int | None:
            if value is None:
                return None
            amount = int(value)
            if amount < 0:
                raise BillingError(f"{field} must be non-negative", status_code=400)
            return amount

        soft = optional_amount(data.get("monthly_soft_micros"), "monthly_soft_micros")
        hard = optional_amount(data.get("hard_limit_micros"), "hard_limit_micros")
        low = optional_amount(data.get("low_balance_micros"), "low_balance_micros")
        if soft is not None and hard is not None and hard < soft:
            raise BillingError("hard_limit_micros must be >= monthly_soft_micros", status_code=400)
        channels = data.get("channels") or ["inbox"]
        if not isinstance(channels, list) or any(c not in {"inbox", "system", "webhook"} for c in channels):
            raise BillingError("channels must be a subset of inbox/system/webhook", status_code=400)
        webhook_url = data.get("webhook_url")
        if webhook_url:
            if not isinstance(webhook_url, str) or len(webhook_url) > 500:
                raise BillingError("webhook_url must be <= 500 chars", status_code=400)
            parsed = urlparse(webhook_url)
            if parsed.scheme not in {"http", "https"} or not parsed.hostname:
                raise BillingError("webhook_url must be an http(s) URL", status_code=400)
            if _private_host(parsed.hostname):
                raise BillingError("webhook_url must not target loopback or private addresses", status_code=400)
        if "webhook" in channels and not webhook_url:
            raise BillingError("webhook channel requires webhook_url", status_code=400)
        enabled = bool(data.get("enabled", True))
        stamp = now()
        with self.store.tx() as connection:
            existing = connection.execute(
                "SELECT triggered, last_period_start FROM tenant_budget_rules WHERE tenant_id = ?",
                (tenant_id,),
            ).fetchone()
            triggered = existing["triggered"] if existing else "{}"
            connection.execute(
                "INSERT INTO tenant_budget_rules"
                " (tenant_id, monthly_soft_micros, hard_limit_micros, low_balance_micros,"
                " channels, webhook_url, enabled, last_period_start, triggered, updated_at, updated_by_member_id)"
                " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)"
                " ON CONFLICT(tenant_id) DO UPDATE SET monthly_soft_micros = excluded.monthly_soft_micros,"
                " hard_limit_micros = excluded.hard_limit_micros, low_balance_micros = excluded.low_balance_micros,"
                " channels = excluded.channels, webhook_url = excluded.webhook_url, enabled = excluded.enabled,"
                " updated_at = excluded.updated_at, updated_by_member_id = excluded.updated_by_member_id",
                (
                    tenant_id, soft, hard, low, json.dumps(channels), webhook_url, int(enabled),
                    None, triggered, stamp, actor_member_id,
                ),
            )
        self.store.audit(tenant_id, actor_member_id, "budget.update", data)
        return self.get_rule(tenant_id)

    def period_spend(self, tenant_id: str, period_id: str | None = None) -> int:
        pid = period_id or period_id_for(__import__("datetime").datetime.now(__import__("datetime").timezone.utc), self._tz())
        with self.store._connect() as connection:
            row = connection.execute(
                "SELECT COALESCE(SUM(charge_micros),0) FROM billing_charges"
                " WHERE tenant_id = ? AND period_start = ? AND status = 'settled'",
                (tenant_id, pid),
            ).fetchone()
        return int(row[0] or 0)

    def would_exceed_hard_limit(self, tenant_id: str, additional_micros: int) -> bool:
        rule = self.get_rule(tenant_id)
        if not rule.get("enabled") or rule.get("hard_limit_micros") is None:
            return False
        spend = self.period_spend(tenant_id)
        return spend + max(0, int(additional_micros)) > int(rule["hard_limit_micros"])

    def wait_for_background(self, timeout: float = 5.0) -> None:
        """Join outstanding webhook delivery threads (used by tests/CLI)."""
        for thread in list(self._webhook_threads):
            thread.join(timeout=timeout)
        self._webhook_threads = [t for t in self._webhook_threads if t.is_alive()]

    def _deliver_webhook(self, event_id: str, rule: dict[str, Any], payload: dict[str, Any]) -> None:
        status, error = self._send("webhook", rule, payload)
        with self.store._connect() as connection:
            connection.execute(
                "UPDATE alert_events SET status = ?, error = ? WHERE id = ?",
                (status, error, event_id),
            )

    def _send(self, channel: str, rule: dict[str, Any], payload: dict[str, Any]) -> tuple[str, str | None]:
        if channel == "inbox":
            return "recorded", None
        if channel == "system":
            if self._notifier is None:
                return "failed", "system notification unavailable"
            try:
                self._notifier(
                    "OpenTalos 计费告警",
                    scrub_alert_text(f"{payload['rule_kind']} threshold={payload['threshold_micros']} current={payload['current_micros']}"),
                )
                return "sent", None
            except Exception as error:  # noqa: BLE001
                return "failed", scrub_alert_text(str(error))
        if channel == "webhook":
            url = rule.get("webhook_url")
            if not url:
                return "failed", "webhook_url is not configured"
            try:
                if self._webhook_sender is not None:
                    self._webhook_sender(url, payload)
                else:
                    response = httpx.post(url, json=payload, timeout=5)
                    if response.status_code >= 400:
                        return "failed", f"webhook returned {response.status_code}"
                return "sent", None
            except Exception as error:  # noqa: BLE001
                return "failed", scrub_alert_text(str(error))
        return "failed", "unknown channel"

    def check(self, tenant_id: str) -> list[dict[str, Any]]:
        """Evaluate thresholds and emit deduplicated alerts; never raises."""
        rule = self.get_rule(tenant_id)
        if not rule.get("enabled"):
            return []
        import datetime

        period_id = period_id_for(datetime.datetime.now(datetime.timezone.utc), self._tz())
        triggered = dict(rule.get("triggered") or {})
        if triggered.get("period") != period_id:
            triggered = {"period": period_id}
        with self.store._connect() as connection:
            wallet = connection.execute(
                "SELECT * FROM wallets WHERE tenant_id = ?", (tenant_id,)
            ).fetchone()
        if wallet is None:
            return []
        available = int(wallet["balance_micros"]) - int(wallet["frozen_micros"])
        spend = self.period_spend(tenant_id, period_id)
        checks = [
            ("low_balance", rule.get("low_balance_micros"), available, "below"),
            ("monthly_soft", rule.get("monthly_soft_micros"), spend, "above"),
            ("hard_limit", rule.get("hard_limit_micros"), spend, "above"),
        ]
        events: list[dict[str, Any]] = []
        changed = False
        for kind, threshold, current, direction in checks:
            if threshold is None:
                triggered.pop(kind, None)
                continue
            hit = (current < int(threshold)) if direction == "below" else (current >= int(threshold))
            if not hit:
                if kind in triggered:
                    triggered.pop(kind, None)
                    changed = True
                continue
            if triggered.get(kind):
                continue
            triggered[kind] = True
            changed = True
            payload = {
                "tenant_id": tenant_id, "rule_kind": kind, "threshold_micros": int(threshold),
                "current_micros": int(current), "period_id": period_id,
            }
            channels = rule.get("channels") or ["inbox"]
            for channel in channels:
                event_id = uuid.uuid4().hex
                if channel == "webhook":
                    # Webhook delivery is asynchronous: settlement must not wait for remote I/O.
                    with self.store._connect() as connection:
                        connection.execute(
                            "INSERT INTO alert_events"
                            " (id, tenant_id, rule_kind, threshold_micros, current_micros, channel, status, error, created_at)"
                            " VALUES (?, ?, ?, ?, ?, ?, 'queued', NULL, ?)",
                            (event_id, tenant_id, kind, int(threshold), int(current), channel, now()),
                        )
                    thread = threading.Thread(
                        target=self._deliver_webhook, args=(event_id, dict(rule), payload), daemon=True
                    )
                    self._webhook_threads.append(thread)
                    thread.start()
                    events.append(
                        {"id": event_id, "tenant_id": tenant_id, "rule_kind": kind,
                         "threshold_micros": int(threshold), "current_micros": int(current),
                         "channel": channel, "status": "queued", "error": None}
                    )
                    continue
                status, error = self._send(channel, rule, payload)
                with self.store._connect() as connection:
                    connection.execute(
                        "INSERT INTO alert_events"
                        " (id, tenant_id, rule_kind, threshold_micros, current_micros, channel, status, error, created_at)"
                        " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                        (event_id, tenant_id, kind, int(threshold), int(current), channel, status, error, now()),
                    )
                events.append(
                    {"id": event_id, "tenant_id": tenant_id, "rule_kind": kind,
                     "threshold_micros": int(threshold), "current_micros": int(current),
                     "channel": channel, "status": status, "error": error}
                )
        if changed:
            with self.store._connect() as connection:
                connection.execute(
                    "UPDATE tenant_budget_rules SET triggered = ?, last_period_start = ? WHERE tenant_id = ?",
                    (json.dumps(triggered), period_id, tenant_id),
                )
        return events

    def emit_governance_alert(
        self, tenant_id: str, *, metric: str, threshold_percent: int,
        limit_value: int, used_value: int, period_id: str,
    ) -> list[dict[str, Any]]:
        """Emit a deduplicated plan quota threshold event through existing channels."""
        rule = self.get_rule(tenant_id)
        if not rule.get("enabled"):
            return []
        kind = f"plan_quota_{metric}_{threshold_percent}"
        payload = {
            "tenant_id": tenant_id, "rule_kind": kind, "metric": metric,
            "threshold_percent": int(threshold_percent), "limit": int(limit_value),
            "used": int(used_value), "period_id": period_id,
            "threshold_micros": int(limit_value), "current_micros": int(used_value),
        }
        channels = rule.get("channels") or ["inbox"]
        events: list[dict[str, Any]] = []
        for channel in channels:
            event_id = uuid.uuid4().hex
            if channel == "webhook":
                with self.store._connect() as connection:
                    connection.execute(
                        "INSERT INTO alert_events"
                        " (id, tenant_id, rule_kind, threshold_micros, current_micros, channel, status, error, created_at)"
                        " VALUES (?, ?, ?, ?, ?, ?, 'queued', NULL, ?)",
                        (event_id, tenant_id, kind, int(limit_value), int(used_value), channel, now()),
                    )
                thread = threading.Thread(
                    target=self._deliver_webhook, args=(event_id, dict(rule), payload), daemon=True
                )
                self._webhook_threads.append(thread)
                thread.start()
                events.append({
                    "id": event_id, "tenant_id": tenant_id, "rule_kind": kind,
                    "threshold_micros": int(limit_value), "current_micros": int(used_value),
                    "channel": channel, "status": "queued", "error": None,
                })
                continue
            try:
                status, error = self._send(channel, rule, payload)
            except Exception as exc:  # noqa: BLE001 - alert delivery never raises to callers
                status, error = "failed", scrub_alert_text(str(exc))
            with self.store._connect() as connection:
                connection.execute(
                    "INSERT INTO alert_events"
                    " (id, tenant_id, rule_kind, threshold_micros, current_micros, channel, status, error, created_at)"
                    " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (
                        event_id, tenant_id, kind, int(limit_value), int(used_value),
                        channel, status, error, now(),
                    ),
                )
            events.append({
                "id": event_id, "tenant_id": tenant_id, "rule_kind": kind,
                "threshold_micros": int(limit_value), "current_micros": int(used_value),
                "channel": channel, "status": status, "error": error,
            })
        return events

    def list_alerts(self, tenant_id: str, *, limit: int = 50) -> list[dict[str, Any]]:
        with self.store._connect() as connection:
            rows = connection.execute(
                "SELECT * FROM alert_events WHERE tenant_id = ? ORDER BY created_at DESC LIMIT ?",
                (tenant_id, max(1, min(limit, 200))),
            ).fetchall()
        return [dict(row) for row in rows]
