"""Atomic gateway admission gate: entitlements, quotas, RPM/TPM, concurrency (019 US3)."""

from __future__ import annotations

import datetime
import fnmatch
import math
import sqlite3
import uuid
from typing import Any

from billing_platform.wallet import period_window

from governance_platform.errors import GovernanceError
from governance_platform.store import GovernanceStore


def _iso(moment: datetime.datetime) -> str:
    return moment.astimezone(datetime.UTC).replace(microsecond=0).isoformat()


def _parse(value: str) -> datetime.datetime:
    parsed = datetime.datetime.fromisoformat(value)
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=datetime.UTC)
    return parsed.astimezone(datetime.UTC)


def _ceil_seconds(delta: float) -> int:
    return max(1, math.ceil(delta))


def model_allowed(allowed_models: list[str] | None, model: str) -> bool:
    patterns = allowed_models or []
    return not patterns or any(fnmatch.fnmatchcase(model, pattern) for pattern in patterns)


def candidate_allowed(allowed_models: list[str] | None, resolved: Any) -> bool:
    patterns = allowed_models or []
    if not patterns:
        return True
    identifiers = []
    model_id = getattr(resolved, "model_id", None)
    provider = getattr(resolved, "provider", None)
    account = getattr(resolved, "account_name", None)
    if model_id:
        identifiers.append(str(model_id))
    if provider and model_id:
        identifiers.append(f"{provider}/{model_id}")
    if provider and account and model_id:
        identifiers.append(f"{provider}/{account}/{model_id}")
    return any(fnmatch.fnmatchcase(identifier, pattern) for pattern in patterns for identifier in identifiers)


class GovernanceGate:
    def __init__(self, store: GovernanceStore, billing, access_store=None) -> None:
        self.store = store
        self.billing = billing
        self.access_store = access_store
        self.on_usage_changed = None

    # ---- internal helpers ---------------------------------------------
    def _tz(self) -> str:
        return str(self.billing.store.config().get("billing_timezone") or "")

    def _period(self, moment: datetime.datetime) -> tuple[str, str, str]:
        period_id, _late = self.billing.invoices.period_for_request(moment)
        start, end = period_window(period_id, self._tz())
        return period_id, start, end

    def _notify(self, tenant_id: str, period_id: str, force_metric: str | None = None) -> None:
        callback = self.on_usage_changed
        if callback is None:
            return
        try:
            callback(tenant_id, period_id, force_metric)
        except Exception:  # noqa: BLE001, S110 - alerts/observability must not block traffic
            pass

    def _record_denial(
        self, *, request_id: str | None, tenant_id: str | None, key_id: str | None,
        model: str | None, category: str, limit_type: str | None, http_status: int,
        retry_after: int | None = None,
    ) -> None:
        self.record_denial(
            request_id=request_id, tenant_id=tenant_id, key_id=key_id, model=model,
            category=category, limit_type=limit_type, http_status=http_status,
            retry_after=retry_after,
        )

    def record_denial(
        self, *, request_id: str | None, tenant_id: str | None, key_id: str | None,
        model: str | None, category: str, limit_type: str | None, http_status: int,
        retry_after: int | None = None,
    ) -> None:
        try:
            with self.store.tx() as connection:
                connection.execute(
                    "INSERT INTO governance_denials"
                    " (id, request_id, tenant_id, key_id, model_requested, category, limit_type,"
                    " http_status, retry_after, created_at)"
                    " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (
                        uuid.uuid4().hex, request_id, tenant_id, key_id, model,
                        category, limit_type, int(http_status), retry_after, self.store.now_iso(),
                    ),
                )
        except Exception:  # noqa: BLE001, S110 - denial recording must not mask rejection
            pass

    def _key_rates(self, key_id: str | None) -> tuple[int | None, int | None]:
        if not key_id:
            return None, None
        try:
            with self.store._connect() as connection:
                row = connection.execute(
                    "SELECT rpm, tpm FROM gateway_keys WHERE id = ?", (key_id,)
                ).fetchone()
        except sqlite3.OperationalError:
            return None, None
        if row is None:
            return None, None
        return row["rpm"], row["tpm"]

    def _cleanup_stale(self, now: datetime.datetime) -> None:
        stale_seconds = int(self.store.config().get("stale_lease_seconds") or 900)
        cutoff = _iso(now - datetime.timedelta(seconds=stale_seconds))
        if self.access_store is not None:
            try:
                self.access_store.cleanup_stale_reservations(cutoff)
            except Exception:  # noqa: BLE001, S110
                pass

    # ---- window checks -------------------------------------------------
    def _window_where(self, scope: str, tenant_id: str, model: str, key_id: str | None) -> tuple[str, list[Any]]:
        if scope == "tenant":
            return "tenant_id = ?", [tenant_id]
        if scope == "model":
            return "tenant_id = ? AND model_requested = ?", [tenant_id, model]
        return "tenant_id = ? AND key_id = ?", [tenant_id, key_id]

    def _rpm_used(self, connection: sqlite3.Connection, where: str, params: list[Any],
                  cutoff: str) -> tuple[int, str | None]:
        row = connection.execute(
            f"SELECT COUNT(*) AS count, MIN(admitted_at) AS oldest FROM governance_leases"
            f" WHERE {where} AND status IN ('pending','active','settled','failed') AND admitted_at > ?",
            [*params, cutoff],
        ).fetchone()
        return int(row["count"] or 0), row["oldest"]

    def _tpm_rows(self, connection: sqlite3.Connection, where: str, params: list[Any],
                  cutoff: str) -> list[sqlite3.Row]:
        return connection.execute(
            f"SELECT tokens, settled_at FROM governance_leases"
            f" WHERE {where} AND status = 'settled' AND settled_at IS NOT NULL AND settled_at > ?"
            f" ORDER BY settled_at ASC",
            [*params, cutoff],
        ).fetchall()

    def _tpm_retry(self, rows: list[sqlite3.Row], limit: int, now: datetime.datetime) -> int:
        total = sum(int(row["tokens"] or 0) for row in rows)
        if limit <= 0:
            return 1
        removed = 0
        for row in rows:
            removed += int(row["tokens"] or 0)
            if total - removed < limit:
                boundary = _parse(row["settled_at"]) + datetime.timedelta(seconds=60)
                return _ceil_seconds((boundary - now).total_seconds())
        return 1

    def _active_count(self, connection: sqlite3.Connection, where: str, params: list[Any],
                      now_iso: str) -> int:
        row = connection.execute(
            f"SELECT COUNT(*) AS count FROM governance_leases"
            f" WHERE {where} AND status IN ('pending','active') AND expires_at > ?",
            [*params, now_iso],
        ).fetchone()
        return int(row["count"] or 0)

    def _reject_rate(
        self, *, tenant_id: str, key_id: str | None, model: str, request_id: str,
        limit_type: str, limit: int, used: int, retry_after: int, now: datetime.datetime,
        code: str = "rate_limit_exceeded",
    ) -> GovernanceError:
        headers = {
            "Retry-After": str(retry_after),
            "X-RateLimit-Limit": str(limit),
            "X-RateLimit-Remaining": str(max(0, limit - used)),
            "X-RateLimit-Reset": str(math.ceil((now + datetime.timedelta(seconds=retry_after)).timestamp())),
        }
        extra = {"limit_type": limit_type, "retry_after": retry_after}
        detail = "tenant rate limit exceeded" if code == "rate_limit_exceeded" else "tenant concurrency limit exceeded"
        if code == "rate_limit_exceeded":
            detail = f"tenant rate limit exceeded ({limit_type})"
        return GovernanceError(
            code, detail, status_code=429, limit_type=limit_type, retry_after=retry_after,
            headers=headers, extra=extra,
        )

    def _reject_quota(self, *, plan: dict[str, Any], limit_type: str, limit: int, used: int,
                      retry_after: int, reset_at: str, end_epoch: int) -> GovernanceError:
        metric = limit_type.removeprefix("monthly_")
        headers = {
            "Retry-After": str(retry_after),
            "X-Quota-Limit": str(limit),
            "X-Quota-Remaining": str(max(0, limit - used)),
            "X-Quota-Reset": str(end_epoch),
            "X-Quota-Metric": metric,
        }
        extra = {
            "limit_type": limit_type, "retry_after": retry_after, "reset_at": reset_at,
            "plan_code": plan.get("code"),
        }
        return GovernanceError(
            "plan_quota_exceeded", f"tenant monthly quota exceeded ({metric})",
            status_code=429, limit_type=limit_type, retry_after=retry_after,
            reset_at=reset_at, headers=headers, extra=extra,
        )

    def _check_limits(
        self, connection: sqlite3.Connection, *, tenant_id: str, key_id: str | None, model: str,
        plan: dict[str, Any] | None, key_rpm: int | None, key_tpm: int | None,
        now: datetime.datetime, now_iso: str, cutoff: str,
    ) -> None:
        def check_rpm(scope: str, limit: int | None, key: str | None = None) -> None:
            if limit is None:
                return
            where, params = self._window_where(scope, tenant_id, model, key)
            used, oldest = self._rpm_used(connection, where, params, cutoff)
            if used >= limit:
                if oldest:
                    retry = _ceil_seconds((_parse(oldest) + datetime.timedelta(seconds=60) - now).total_seconds())
                else:
                    retry = 1
                raise self._reject_rate(
                    tenant_id=tenant_id, key_id=key_id, model=model, request_id="",
                    limit_type="rpm", limit=limit, used=used, retry_after=retry, now=now,
                )

        def check_tpm(scope: str, limit: int | None, key: str | None = None) -> None:
            if limit is None:
                return
            where, params = self._window_where(scope, tenant_id, model, key)
            rows = self._tpm_rows(connection, where, params, cutoff)
            used = sum(int(row["tokens"] or 0) for row in rows)
            if used >= limit or limit == 0:
                retry = self._tpm_retry(rows, limit, now)
                raise self._reject_rate(
                    tenant_id=tenant_id, key_id=key_id, model=model, request_id="",
                    limit_type="tpm", limit=limit, used=used, retry_after=retry, now=now,
                )

        def check_concurrency(scope: str, limit: int | None) -> None:
            if limit is None:
                return
            where, params = self._window_where(scope, tenant_id, model, key_id)
            active = self._active_count(connection, where, params, now_iso)
            if active >= limit:
                raise GovernanceError(
                    "concurrency_limit_exceeded", "tenant concurrency limit exceeded",
                    status_code=429, limit_type="max_concurrency", retry_after=1,
                    headers={"Retry-After": "1"},
                    extra={"limit_type": "max_concurrency", "retry_after": 1},
                )

        if plan is not None:
            check_rpm("tenant", plan.get("rpm"))
            check_tpm("tenant", plan.get("tpm"))
            check_concurrency("tenant", plan.get("max_concurrency"))
            for override in plan.get("model_rate_limits") or []:
                pattern = str(override.get("model_pattern") or "")
                if not pattern or not fnmatch.fnmatchcase(model, pattern):
                    continue
                check_rpm("model", override.get("rpm"))
                check_tpm("model", override.get("tpm"))
                check_concurrency("model", override.get("max_concurrency"))
        if key_id:
            check_rpm("key", key_rpm, key=key_id)
            check_tpm("key", key_tpm, key=key_id)

    # ---- admission -----------------------------------------------------
    def admit(
        self, principal: dict[str, Any], model: str, *, request_id: str | None = None
    ) -> dict[str, Any] | None:
        if principal.get("local"):
            return None
        tenant_id = principal.get("tenant_id") or self.billing.default_tenant_id()
        key_id = principal.get("id")
        plan, _assignment = self.store.current_plan(tenant_id)
        key_rpm, key_tpm = self._key_rates(key_id)
        if plan is None and key_rpm is None and key_tpm is None:
            return None
        now = self.store.now()
        now_iso = self.store.now_iso()
        cutoff = _iso(now - datetime.timedelta(seconds=60))
        period_id, _start, period_end = self._period(now)
        end_dt = _parse(period_end)
        reset_retry = _ceil_seconds((end_dt - now).total_seconds())
        internal_request_id = request_id or uuid.uuid4().hex
        self._cleanup_stale(now)
        try:
            with self.store.tx() as connection:
                # stale lease cleanup inside the admission transaction
                connection.execute(
                    "UPDATE governance_leases SET status = 'released', finished_at = ?,"
                    " error_category = 'stale_pending'"
                    " WHERE status = 'pending' AND expires_at <= ?",
                    (now_iso, now_iso),
                )
                connection.execute(
                    "UPDATE governance_leases SET status = 'failed', finished_at = ?,"
                    " error_category = 'stale_active'"
                    " WHERE status = 'active' AND expires_at <= ?",
                    (now_iso, now_iso),
                )
                if plan is not None:
                    allowed = plan.get("allowed_models") or []
                    if not model_allowed(allowed, model):
                        raise GovernanceError(
                            "model_not_entitled", "model is not allowed by tenant plan",
                            status_code=403,
                        )
                    if plan.get("overage_mode") == "block":
                        usage_row = connection.execute(
                            "SELECT * FROM governance_period_usage WHERE tenant_id = ? AND period_id = ?",
                            (tenant_id, period_id),
                        ).fetchone()
                        used_requests = int(usage_row["requests"]) if usage_row else 0
                        used_tokens = int(usage_row["tokens"]) if usage_row else 0
                        used_cost = int(usage_row["cost_micros"]) if usage_row else 0
                        pending = int(connection.execute(
                            "SELECT COUNT(*) FROM governance_leases"
                            " WHERE tenant_id = ? AND period_id = ? AND status = 'pending'",
                            (tenant_id, period_id),
                        ).fetchone()[0])
                        for metric, limit, used in (
                            ("monthly_requests", plan.get("monthly_requests"), used_requests + pending),
                            ("monthly_tokens", plan.get("monthly_tokens"), used_tokens),
                            ("monthly_cost_micros", plan.get("monthly_cost_micros"), used_cost),
                        ):
                            if limit is not None and used >= int(limit):
                                raise self._reject_quota(
                                    plan=plan, limit_type=metric, limit=int(limit), used=used,
                                    retry_after=reset_retry, reset_at=period_end,
                                    end_epoch=int(end_dt.timestamp()),
                                )
                self._check_limits(
                    connection, tenant_id=tenant_id, key_id=key_id, model=model, plan=plan,
                    key_rpm=key_rpm, key_tpm=key_tpm, now=now, now_iso=now_iso,
                    cutoff=cutoff,
                )
                stale_seconds = int(self.store.config().get("stale_lease_seconds") or 900)
                expires_at = _iso(now + datetime.timedelta(seconds=stale_seconds))
                lease_id = uuid.uuid4().hex
                for _attempt in range(3):
                    try:
                        connection.execute(
                            "INSERT INTO governance_leases"
                            " (id, request_id, tenant_id, key_id, model_requested, model_resolved,"
                            " period_id, status, admitted_at, started_at, finished_at, settled_at,"
                            " expires_at, input_tokens, output_tokens, tokens, cost_micros, error_category)"
                            " VALUES (?, ?, ?, ?, ?, NULL, ?, 'pending', ?, NULL, NULL, NULL, ?, 0, 0, 0, 0, NULL)",
                            (
                                lease_id, internal_request_id, tenant_id, key_id, model,
                                period_id, now_iso, expires_at,
                            ),
                        )
                        break
                    except sqlite3.IntegrityError:
                        internal_request_id = uuid.uuid4().hex
                        lease_id = uuid.uuid4().hex
                else:
                    raise GovernanceError("governance_busy", "could not allocate request lease", status_code=503)
            return {
                "lease": {
                    "id": lease_id, "request_id": internal_request_id, "tenant_id": tenant_id,
                    "key_id": key_id, "model_requested": model, "period_id": period_id,
                    "status": "pending", "admitted_at": now_iso, "expires_at": expires_at,
                },
                "plan": plan,
            }
        except GovernanceError as error:
            metric = None
            if error.limit_type:
                metric = {
                    "monthly_requests": "requests",
                    "monthly_tokens": "tokens",
                    "monthly_cost_micros": "cost_micros",
                }.get(error.limit_type)
            self._record_denial(
                request_id=internal_request_id, tenant_id=tenant_id, key_id=key_id, model=model,
                category=error.code, limit_type=error.limit_type,
                http_status=error.status_code, retry_after=error.retry_after,
            )
            if error.code == "plan_quota_exceeded":
                self._notify(tenant_id, period_id, force_metric=metric)
            raise

    # ---- lifecycle -----------------------------------------------------
    def mark_started(self, lease_id: str) -> dict[str, Any] | None:
        now_iso = self.store.now_iso()
        changed: dict[str, Any] | None = None
        with self.store.tx() as connection:
            row = connection.execute(
                "SELECT * FROM governance_leases WHERE id = ?", (lease_id,)
            ).fetchone()
            if row is None:
                return None
            if row["status"] != "pending":
                return dict(row)
            connection.execute(
                "UPDATE governance_leases SET status = 'active', started_at = ? WHERE id = ?",
                (now_iso, lease_id),
            )
            connection.execute(
                "INSERT INTO governance_period_usage"
                " (tenant_id, period_id, requests, tokens, cost_micros, updated_at)"
                " VALUES (?, ?, 1, 0, 0, ?)"
                " ON CONFLICT(tenant_id, period_id) DO UPDATE SET"
                " requests = requests + 1, updated_at = excluded.updated_at",
                (row["tenant_id"], row["period_id"], now_iso),
            )
            changed = dict(connection.execute(
                "SELECT * FROM governance_leases WHERE id = ?", (lease_id,)
            ).fetchone())
        if changed is not None:
            self._notify(changed["tenant_id"], changed["period_id"])
        return changed

    def settle_lease(
        self, request_id: str, *, input_tokens: int = 0, output_tokens: int = 0,
        tokens: int | None = None, cost_micros: int = 0,
    ) -> dict[str, Any] | None:
        now_iso = self.store.now_iso()
        total_tokens = max(0, int(tokens if tokens is not None else input_tokens + output_tokens))
        result: dict[str, Any] | None = None
        with self.store.tx() as connection:
            row = connection.execute(
                "SELECT * FROM governance_leases WHERE request_id = ?", (request_id,)
            ).fetchone()
            if row is None:
                return None
            if row["status"] in {"settled", "released"}:
                return dict(row)
            was_pending = row["status"] == "pending"
            connection.execute(
                "UPDATE governance_leases SET status = 'settled', settled_at = ?,"
                " finished_at = COALESCE(finished_at, ?), input_tokens = ?, output_tokens = ?,"
                " tokens = ?, cost_micros = ?, error_category = NULL WHERE id = ?",
                (
                    now_iso, now_iso, max(0, int(input_tokens)), max(0, int(output_tokens)),
                    total_tokens, max(0, int(cost_micros)), row["id"],
                ),
            )
            connection.execute(
                "INSERT INTO governance_period_usage"
                " (tenant_id, period_id, requests, tokens, cost_micros, updated_at)"
                " VALUES (?, ?, ?, ?, ?, ?)"
                " ON CONFLICT(tenant_id, period_id) DO UPDATE SET"
                " requests = requests + excluded.requests, tokens = tokens + excluded.tokens,"
                " cost_micros = cost_micros + excluded.cost_micros, updated_at = excluded.updated_at",
                (
                    row["tenant_id"], row["period_id"], 1 if was_pending else 0,
                    total_tokens, max(0, int(cost_micros)), now_iso,
                ),
            )
            result = dict(connection.execute(
                "SELECT * FROM governance_leases WHERE id = ?", (row["id"],)
            ).fetchone())
        if result is not None:
            self._notify(result["tenant_id"], result["period_id"])
        return result

    def _finish(self, *, lease_id: str | None = None, request_id: str | None = None) -> dict[str, Any] | None:
        now_iso = self.store.now_iso()
        with self.store.tx() as connection:
            if lease_id is not None:
                row = connection.execute(
                    "SELECT * FROM governance_leases WHERE id = ?", (lease_id,)
                ).fetchone()
            else:
                row = connection.execute(
                    "SELECT * FROM governance_leases WHERE request_id = ?", (request_id,)
                ).fetchone()
            if row is None:
                return None
            status = row["status"]
            if status == "pending":
                connection.execute(
                    "UPDATE governance_leases SET status = 'released', finished_at = ?,"
                    " error_category = 'preflight_failed' WHERE id = ?",
                    (now_iso, row["id"]),
                )
            elif status == "active":
                connection.execute(
                    "UPDATE governance_leases SET status = 'failed', finished_at = ?,"
                    " error_category = 'upstream_failed' WHERE id = ?",
                    (now_iso, row["id"]),
                )
            elif status == "failed" and row["finished_at"] is None:
                connection.execute(
                    "UPDATE governance_leases SET finished_at = ? WHERE id = ?",
                    (now_iso, row["id"]),
                )
            return dict(connection.execute(
                "SELECT * FROM governance_leases WHERE id = ?", (row["id"],)
            ).fetchone())

    def finish(self, lease_id: str) -> dict[str, Any] | None:
        return self._finish(lease_id=lease_id)

    def finish_by_request(self, request_id: str) -> dict[str, Any] | None:
        return self._finish(request_id=request_id)

    # ---- snapshots / maintenance --------------------------------------
    def window_snapshot(self, tenant_id: str) -> dict[str, int]:
        now = self.store.now()
        now_iso = _iso(now)
        cutoff = _iso(now - datetime.timedelta(seconds=60))
        with self.store._connect() as connection:
            rpm = int(connection.execute(
                "SELECT COUNT(*) FROM governance_leases WHERE tenant_id = ?"
                " AND status IN ('pending','active','settled','failed') AND admitted_at > ?",
                (tenant_id, cutoff),
            ).fetchone()[0])
            tpm = int(connection.execute(
                "SELECT COALESCE(SUM(tokens),0) FROM governance_leases WHERE tenant_id = ?"
                " AND status = 'settled' AND settled_at > ?",
                (tenant_id, cutoff),
            ).fetchone()[0])
            active = int(connection.execute(
                "SELECT COUNT(*) FROM governance_leases WHERE tenant_id = ?"
                " AND status IN ('pending','active') AND expires_at > ?",
                (tenant_id, now_iso),
            ).fetchone()[0])
            pending = int(connection.execute(
                "SELECT COUNT(*) FROM governance_leases WHERE tenant_id = ? AND status = 'pending'"
                " AND expires_at > ?",
                (tenant_id, now_iso),
            ).fetchone()[0])
        return {"rpm": rpm, "tpm": tpm, "active": active, "in_flight": active + pending}

    def check_schedule(self) -> dict[str, int]:
        now = self.store.now()
        now_iso = _iso(now)
        purge_before = _iso(now - datetime.timedelta(hours=24))
        self._cleanup_stale(now)
        with self.store.tx() as connection:
            released = connection.execute(
                "UPDATE governance_leases SET status = 'released', finished_at = ?,"
                " error_category = 'stale_pending' WHERE status = 'pending' AND expires_at <= ?",
                (now_iso, now_iso),
            ).rowcount
            failed = connection.execute(
                "UPDATE governance_leases SET status = 'failed', finished_at = ?,"
                " error_category = 'stale_active' WHERE status = 'active' AND expires_at <= ?",
                (now_iso, now_iso),
            ).rowcount
            purged = connection.execute(
                "DELETE FROM governance_leases WHERE status IN ('settled','failed','released')"
                " AND finished_at IS NOT NULL AND finished_at < ?",
                (purge_before,),
            ).rowcount
        return {"released_pending": int(released or 0), "failed_active": int(failed or 0), "purged": int(purged or 0)}
