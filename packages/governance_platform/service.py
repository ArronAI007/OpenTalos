"""GovernanceService facade: plans, usage, denials, audit, alerts and cleanup (019)."""

from __future__ import annotations

import datetime
import json
import re
from typing import Any

from billing_platform.auth import BillingError
from billing_platform.wallet import period_id_for, period_window

from governance_platform.errors import GovernanceError
from governance_platform.gate import GovernanceGate
from governance_platform.plans import PlanService
from governance_platform.store import GovernanceStore

CATEGORIES = {
    "model_not_entitled", "plan_quota_exceeded", "rate_limit_exceeded",
    "concurrency_limit_exceeded", "insufficient_balance", "budget_exhausted",
    "tenant_suspended", "pricing_missing", "invalid_request",
}
PERIOD_RE = re.compile(r"^\d{4}-(0[1-9]|1[0-2])$")
CONFIG_KEYS = {"quota_alert_thresholds", "stale_lease_seconds"}


def _parse_time(value: str | None, code: str) -> str | None:
    if not value:
        return None
    clean = str(value).strip()
    try:
        parsed = datetime.datetime.fromisoformat(clean)
    except ValueError as error:
        raise GovernanceError(code, "invalid ISO time filter", status_code=400) from error
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=datetime.UTC)
    return parsed.astimezone(datetime.UTC).replace(microsecond=0).isoformat()


class GovernanceService:
    def __init__(
        self, path, *, billing, access_store=None, clock=None, notifier=None,
    ) -> None:
        self.billing = billing
        self.store = GovernanceStore(path, clock=clock)
        if access_store is None:
            from gateway_access.store import GatewayAccessStore

            access_store = GatewayAccessStore(path)
        self.access_store = access_store
        self.plans = PlanService(self.store, billing)
        self.gate = GovernanceGate(self.store, billing, access_store=access_store)
        self.gate.on_usage_changed = self._evaluate_alerts_safe
        self.notifier = notifier
        if hasattr(billing.auth, "tenant_created_hook"):
            billing.auth.tenant_created_hook = self._on_tenant_created
        if hasattr(billing, "on_charge_settled"):
            billing.on_charge_settled = self._on_charge_settled
            billing.on_charge_released = self._on_charge_released

    # ---- plan wrappers -------------------------------------------------
    def list_plans(self, **kwargs) -> list[dict[str, Any]]:
        return self.plans.list_plans(**kwargs)

    def get_plan(self, plan_id: str) -> dict[str, Any]:
        return self.plans.get_plan(plan_id)

    def create_plan(self, data: dict[str, Any], actor=None, *, client_ip=None) -> dict[str, Any]:
        return self.plans.create_plan(data, actor, client_ip=client_ip)

    def update_plan(self, plan_id: str, data: dict[str, Any], actor=None, *, client_ip=None) -> dict[str, Any]:
        return self.plans.update_plan(plan_id, data, actor, client_ip=client_ip)

    def archive_plan(self, plan_id: str, actor=None, *, client_ip=None) -> dict[str, Any]:
        return self.plans.archive_plan(plan_id, actor, client_ip=client_ip)

    def current_plan(self, tenant_id: str) -> dict[str, Any]:
        return self.plans.current_plan_payload(tenant_id)

    def assign_plan(self, tenant_id: str, plan_id: str | None, actor=None, *, reason: str = "",
                    client_ip=None) -> dict[str, Any]:
        return self.plans.assign_plan(tenant_id, plan_id, actor, reason=reason, client_ip=client_ip)

    def plan_history(self, tenant_id: str, limit: int = 50) -> dict[str, Any]:
        return self.plans.history(tenant_id, limit=limit)

    def config(self) -> dict[str, Any]:
        return self.store.config()

    # ---- config --------------------------------------------------------
    def update_config(self, data: dict[str, Any], actor=None, *, client_ip=None) -> dict[str, Any]:
        if not isinstance(data, dict):
            raise GovernanceError("invalid_governance_config", "config must be an object", status_code=400)
        unknown = set(data) - CONFIG_KEYS
        if unknown:
            raise GovernanceError(
                "invalid_governance_config", f"unknown config keys: {sorted(unknown)}", status_code=400
            )
        current = self.store.config()
        merged = dict(current)
        merged.update(data)
        thresholds = merged.get("quota_alert_thresholds")
        if (
            not isinstance(thresholds, list)
            or len(thresholds) > 10
            or any(isinstance(v, bool) or not isinstance(v, int) or v < 1 or v > 100 for v in thresholds)
            or thresholds != sorted(set(thresholds))
        ):
            raise GovernanceError(
                "invalid_governance_config",
                "quota_alert_thresholds must be a sorted unique integer array within 1-100",
                status_code=400,
            )
        stale = merged.get("stale_lease_seconds")
        if isinstance(stale, bool) or not isinstance(stale, int) or not 60 <= stale <= 86400:
            raise GovernanceError(
                "invalid_governance_config", "stale_lease_seconds must be 60-86400", status_code=400
            )
        for key in data:
            self.store.set_config(key, merged[key])
        self.plans._audit(
            None, "governance.config.update", actor,
            {"changed": sorted(data), "quota_alert_thresholds": merged["quota_alert_thresholds"],
             "stale_lease_seconds": merged["stale_lease_seconds"]},
            target_type="config", target_id="governance", client_ip=client_ip,
        )
        return self.store.config()

    # ---- usage ---------------------------------------------------------
    def usage(self, tenant_id: str, period_id: str | None = None) -> dict[str, Any]:
        self.plans._tenant_exists(tenant_id)
        now = self.store.now()
        tz = str(self.billing.store.config().get("billing_timezone") or "")
        current_natural = period_id_for(now, tz)
        current_pid, _late = self.billing.invoices.period_for_request(now)
        if period_id is not None:
            if not isinstance(period_id, str) or not PERIOD_RE.fullmatch(period_id):
                raise GovernanceError("invalid_period", "period_id must be YYYY-MM", status_code=400)
            if period_id > current_natural:
                raise GovernanceError("invalid_period", "future period is not allowed", status_code=400)
            pid = period_id
        else:
            pid = current_pid
        start, end = period_window(pid, tz)
        plan, _assignment = self.store.current_plan(tenant_id)
        with self.store._connect() as connection:
            row = connection.execute(
                "SELECT * FROM governance_period_usage WHERE tenant_id = ? AND period_id = ?",
                (tenant_id, pid),
            ).fetchone()
        used = {
            "requests": int(row["requests"]) if row else 0,
            "tokens": int(row["tokens"]) if row else 0,
            "cost_micros": int(row["cost_micros"]) if row else 0,
        }
        limits = {
            "requests": plan.get("monthly_requests") if plan else None,
            "tokens": plan.get("monthly_tokens") if plan else None,
            "cost_micros": plan.get("monthly_cost_micros") if plan else None,
        }
        overage_mode = plan.get("overage_mode") if plan else None
        quotas: dict[str, Any] = {}
        for metric in ("requests", "tokens", "cost_micros"):
            limit = limits[metric]
            value = used[metric]
            remaining = max(0, int(limit) - value) if limit is not None else None
            overage = max(0, value - int(limit)) if limit is not None else 0
            if limit is None:
                percent = None
            elif int(limit) == 0:
                percent = 100 if value > 0 else 0
            else:
                percent = round(value * 100 / int(limit), 2)
            quotas[metric] = {
                "limit": limit, "used": value, "remaining": remaining,
                "percent": percent, "overage": overage, "overage_mode": overage_mode,
            }
        snapshot = self.gate.window_snapshot(tenant_id)
        rate_limits = {
            "rpm": {"limit": plan.get("rpm") if plan else None, "used": snapshot["rpm"]},
            "tpm": {"limit": plan.get("tpm") if plan else None, "used": snapshot["tpm"]},
            "max_concurrency": {
                "limit": plan.get("max_concurrency") if plan else None,
                "active": snapshot["active"],
            },
        }
        return {
            "tenant_id": tenant_id,
            "period_id": pid,
            "period_start": start,
            "period_end": end,
            "reset_at": end,
            "plan": plan,
            "legacy": plan is None,
            "quotas": quotas,
            "in_flight_requests": snapshot["in_flight"],
            "rate_limits": rate_limits,
            "model_rate_limits": plan.get("model_rate_limits", []) if plan else [],
            "allowed_models": plan.get("allowed_models", []) if plan else [],
        }

    # ---- denials / audit ----------------------------------------------
    def denials(
        self, tenant_id: str, *, category: str | None = None, date_from: str | None = None,
        date_to: str | None = None, limit: int = 100,
    ) -> dict[str, Any]:
        self.plans._tenant_exists(tenant_id)
        if category is not None and category not in CATEGORIES:
            raise GovernanceError("invalid_denial_filter", "unknown denial category", status_code=400)
        start = _parse_time(date_from, "invalid_denial_filter")
        finish = _parse_time(date_to, "invalid_denial_filter")
        clauses = ["tenant_id = ?"]
        values: list[Any] = [tenant_id]
        if category:
            clauses.append("category = ?")
            values.append(category)
        if start:
            clauses.append("created_at >= ?")
            values.append(start)
        if finish:
            clauses.append("created_at < ?")
            values.append(finish)
        where = " AND ".join(clauses)
        limit = max(1, min(int(limit), 500))
        with self.store._connect() as connection:
            rows = connection.execute(
                f"SELECT * FROM governance_denials WHERE {where} ORDER BY created_at DESC, rowid DESC LIMIT ?",
                [*values, limit],
            ).fetchall()
            summary_rows = connection.execute(
                f"SELECT category, COUNT(*) AS count FROM governance_denials WHERE {where} GROUP BY category",
                values,
            ).fetchall()
        return {
            "tenant_id": tenant_id,
            "denials": [dict(row) for row in rows],
            "summary": {row["category"]: int(row["count"]) for row in summary_rows},
        }

    def audit(
        self, *, tenant_id: str | None = None, include_platform: bool = False,
        action: str | None = None, date_from: str | None = None, date_to: str | None = None,
        limit: int = 100,
    ) -> list[dict[str, Any]]:
        start = _parse_time(date_from, "invalid_filter")
        finish = _parse_time(date_to, "invalid_filter")
        clauses: list[str] = []
        values: list[Any] = []
        if tenant_id:
            if include_platform:
                clauses.append("(tenant_id = ? OR tenant_id IS NULL)")
            else:
                clauses.append("tenant_id = ?")
            values.append(tenant_id)
        else:
            clauses.append("tenant_id IS NULL")
        if action:
            clauses.append("action = ?")
            values.append(action)
        if start:
            clauses.append("created_at >= ?")
            values.append(start)
        if finish:
            clauses.append("created_at < ?")
            values.append(finish)
        where = f" WHERE {' AND '.join(clauses)}" if clauses else ""
        limit = max(1, min(int(limit), 500))
        with self.store._connect() as connection:
            rows = connection.execute(
                f"SELECT * FROM tenant_audit_log{where} ORDER BY created_at DESC, rowid DESC LIMIT ?",
                [*values, limit],
            ).fetchall()
        events = []
        for row in rows:
            item = dict(row)
            try:
                item["details"] = json.loads(item.get("details") or "{}")
            except (TypeError, json.JSONDecodeError):
                item["details"] = {}
            events.append(item)
        return events

    # ---- denial recording ---------------------------------------------
    def record_billing_denial(
        self, principal: dict[str, Any] | None, model: str | None, request_id: str | None,
        error: BillingError,
    ) -> None:
        code = error.code if error.code in CATEGORIES else "invalid_request"
        principal = principal or {}
        tenant_id = principal.get("tenant_id") or self.billing.default_tenant_id()
        key_id = None if principal.get("local") else principal.get("id")
        self.gate.record_denial(
            request_id=request_id, tenant_id=tenant_id, key_id=key_id, model=model,
            category=code, limit_type=None, http_status=error.status_code, retry_after=None,
        )

    # ---- hooks ---------------------------------------------------------
    def _on_tenant_created(self, tenant_id: str, actor: dict[str, Any] | None) -> None:
        self.plans.on_tenant_created(tenant_id, actor)

    def _on_charge_settled(self, charge: dict[str, Any]) -> None:
        request_id = charge.get("request_id")
        if not request_id:
            return
        input_tokens = int(charge.get("input_tokens") or 0)
        output_tokens = int(charge.get("output_tokens") or 0)
        cost = int(charge.get("charge_micros") or 0) + int(charge.get("free_used_micros") or 0)
        self.gate.settle_lease(
            request_id, input_tokens=input_tokens, output_tokens=output_tokens,
            tokens=input_tokens + output_tokens, cost_micros=cost,
        )

    def _on_charge_released(self, charge: dict[str, Any]) -> None:
        request_id = charge.get("request_id")
        if request_id:
            self.gate.finish_by_request(request_id)

    # ---- alert evaluation ---------------------------------------------
    def _evaluate_alerts_safe(self, tenant_id: str, period_id: str, force_metric: str | None = None) -> None:
        try:
            self._evaluate_alerts(tenant_id, period_id, force_metric=force_metric)
        except Exception:  # noqa: BLE001, S110 - alerting must not block traffic
            pass

    def _evaluate_alerts(self, tenant_id: str, period_id: str, force_metric: str | None = None) -> None:
        plan, _assignment = self.store.current_plan(tenant_id)
        if plan is None:
            return
        with self.store._connect() as connection:
            row = connection.execute(
                "SELECT * FROM governance_period_usage WHERE tenant_id = ? AND period_id = ?",
                (tenant_id, period_id),
            ).fetchone()
        used_map = {
            "requests": int(row["requests"]) if row else 0,
            "tokens": int(row["tokens"]) if row else 0,
            "cost_micros": int(row["cost_micros"]) if row else 0,
        }
        limit_map = {
            "requests": plan.get("monthly_requests"),
            "tokens": plan.get("monthly_tokens"),
            "cost_micros": plan.get("monthly_cost_micros"),
        }
        thresholds = self.store.config().get("quota_alert_thresholds") or [80, 100]
        for metric, limit in limit_map.items():
            if limit is None:
                continue
            limit_value = int(limit)
            used_value = used_map[metric]
            for threshold in thresholds:
                if limit_value == 0:
                    reached = force_metric == metric or used_value > 0
                else:
                    reached = used_value * 100 >= int(threshold) * limit_value
                if not reached:
                    continue
                with self.store.tx() as connection:
                    inserted = connection.execute(
                        "INSERT OR IGNORE INTO governance_alert_state"
                        " (tenant_id, period_id, metric, threshold_percent, triggered_at)"
                        " VALUES (?, ?, ?, ?, ?)",
                        (tenant_id, period_id, metric, int(threshold), self.store.now_iso()),
                    ).rowcount
                if not inserted:
                    continue
                try:
                    self.billing.alerts.emit_governance_alert(
                        tenant_id, metric=metric, threshold_percent=int(threshold),
                        limit_value=limit_value, used_value=used_value, period_id=period_id,
                    )
                except Exception:  # noqa: BLE001, S110 - delivery failure must not block requests
                    pass

    # ---- maintenance ---------------------------------------------------
    def check_schedule(self) -> dict[str, int]:
        return self.gate.check_schedule()
