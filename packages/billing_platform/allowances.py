"""Free allowance grants, consumption and expiry (017 US3)."""

from __future__ import annotations

import datetime
import json
import sqlite3
import uuid
from typing import Any

from billing_platform.auth import BillingError
from billing_platform.store import BillingStore, now

KINDS = ("amount", "tokens")
PERIOD_TYPES = ("once", "monthly", "weekly")


def _parse_iso(value: str | None, field: str) -> str | None:
    if not value:
        return None
    try:
        parsed = datetime.datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as error:
        raise BillingError(f"{field} must be an ISO timestamp", status_code=400) from error
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=datetime.timezone.utc)
    return parsed.astimezone(datetime.timezone.utc).replace(microsecond=0).isoformat()


class AllowanceService:
    def __init__(self, store: BillingStore) -> None:
        self.store = store

    def _expire_due(self, connection: sqlite3.Connection, tenant_id: str) -> None:
        stamp = now()
        connection.execute(
            "UPDATE free_allowance_grants SET status = 'expired'"
            " WHERE tenant_id = ? AND status = 'active' AND expires_at IS NOT NULL"
            " AND expires_at <= ?",
            (tenant_id, stamp),
        )

    def list_allowances(self, tenant_id: str) -> list[dict[str, Any]]:
        with self.store._connect() as connection:
            self._expire_due(connection, tenant_id)
            rows = connection.execute(
                "SELECT * FROM free_allowance_grants WHERE tenant_id = ?"
                " ORDER BY created_at DESC, rowid DESC",
                (tenant_id,),
            ).fetchall()
        return [dict(row) for row in rows]

    def grant_rules(self) -> list[dict[str, Any]]:
        rules = self.store.config().get("free_grant_rules") or []
        return list(rules) if isinstance(rules, list) else []

    def set_grant_rules(self, rules: list[dict[str, Any]], actor_member_id: str | None = None) -> list[dict[str, Any]]:
        if not isinstance(rules, list):
            raise BillingError("free_grant_rules must be a list", status_code=400)
        cleaned: list[dict[str, Any]] = []
        for index, rule in enumerate(rules):
            if not isinstance(rule, dict):
                raise BillingError("each grant rule must be an object", status_code=400)
            kind = rule.get("kind")
            if kind not in {"amount", "tokens"}:
                raise BillingError("rule kind must be amount or tokens", status_code=400)
            period_type = rule.get("period_type", "monthly")
            if period_type not in PERIOD_TYPES:
                raise BillingError("rule period_type must be once/monthly/weekly", status_code=400)
            entry: dict[str, Any] = {
                "rule_id": str(rule.get("rule_id") or f"rule-{index}"),
                "kind": kind,
                "period_type": period_type,
                "scope_model": rule.get("scope_model") or None,
            }
            if kind == "amount":
                amount = int(rule.get("amount_micros") or rule.get("total_micros") or 0)
                if amount <= 0:
                    raise BillingError("amount rule requires positive amount_micros", status_code=400)
                entry["amount_micros"] = amount
            else:
                tokens = int(rule.get("tokens") or rule.get("total_tokens") or 0)
                if tokens <= 0:
                    raise BillingError("tokens rule requires positive tokens", status_code=400)
                entry["tokens"] = tokens
            cleaned.append(entry)
        self.store.set_config("free_grant_rules", cleaned)
        self.store.audit(None, actor_member_id, "allowance.rules", {"count": len(cleaned)})
        return cleaned

    def grant(
        self,
        tenant_id: str,
        *,
        kind: str,
        total_micros: int = 0,
        total_tokens: int = 0,
        scope_model: str | None = None,
        period_type: str = "once",
        expires_at: str | None = None,
        source: str = "manual",
        rule_id: str | None = None,
        period_start: str | None = None,
        actor_member_id: str | None = None,
        note: str | None = None,
    ) -> dict[str, Any]:
        if kind not in KINDS:
            raise BillingError("kind must be amount or tokens", status_code=400)
        if kind == "amount" and int(total_micros) <= 0:
            raise BillingError("amount allowance requires positive total_micros", status_code=400)
        if kind == "tokens" and int(total_tokens) <= 0:
            raise BillingError("tokens allowance requires positive total_tokens", status_code=400)
        if period_type not in PERIOD_TYPES:
            raise BillingError("period_type must be once/monthly/weekly", status_code=400)
        expiry = _parse_iso(expires_at, "expires_at")
        grant_id = uuid.uuid4().hex
        with self.store.tx() as connection:
            connection.execute(
                "INSERT INTO free_allowance_grants"
                " (id, tenant_id, kind, scope_model, total_micros, total_tokens, used_micros,"
                " used_tokens, source, rule_id, period_type, period_start, expires_at, status,"
                " created_by_member_id, note, created_at)"
                " VALUES (?, ?, ?, ?, ?, ?, 0, 0, ?, ?, ?, ?, ?, 'active', ?, ?, ?)",
                (
                    grant_id, tenant_id, kind, scope_model or None,
                    max(0, int(total_micros)), max(0, int(total_tokens)),
                    source, rule_id, period_type, period_start, expiry,
                    actor_member_id, (note or "")[:200] or None, now(),
                ),
            )
            row = connection.execute(
                "SELECT * FROM free_allowance_grants WHERE id = ?", (grant_id,)
            ).fetchone()
        self.store.audit(
            tenant_id, actor_member_id, "allowance.grant",
            {"kind": kind, "total_micros": int(total_micros), "total_tokens": int(total_tokens), "source": source},
        )
        return dict(row)

    def revoke(self, tenant_id: str, grant_id: str, actor_member_id: str | None = None) -> dict[str, Any]:
        with self.store.tx() as connection:
            row = connection.execute(
                "SELECT * FROM free_allowance_grants WHERE id = ? AND tenant_id = ?",
                (grant_id, tenant_id),
            ).fetchone()
            if row is None:
                raise BillingError("allowance not found", status_code=404)
            connection.execute(
                "UPDATE free_allowance_grants SET status = 'revoked' WHERE id = ?", (grant_id,)
            )
            updated = connection.execute(
                "SELECT * FROM free_allowance_grants WHERE id = ?", (grant_id,)
            ).fetchone()
        self.store.audit(tenant_id, actor_member_id, "allowance.revoke", {"grant_id": grant_id})
        return dict(updated)

    def auto_grant(self, tenant_id: str, *, period_id: str, period_end: str) -> int:
        """Grant configured periodic allowances for the given period (idempotent)."""
        granted = 0
        for rule in self.grant_rules():
            period_type = rule.get("period_type", "monthly")
            if period_type == "once":
                continue
            with self.store._connect() as connection:
                exists = connection.execute(
                    "SELECT 1 FROM free_allowance_grants WHERE tenant_id = ? AND source = 'auto'"
                    " AND rule_id = ? AND period_start = ? AND kind = ?"
                    " AND COALESCE(scope_model, '') = COALESCE(?, '')",
                    (tenant_id, rule.get("rule_id"), period_id, rule["kind"], rule.get("scope_model")),
                ).fetchone()
            if exists is not None:
                continue
            try:
                self.grant(
                    tenant_id,
                    kind=rule["kind"],
                    total_micros=int(rule.get("amount_micros") or 0),
                    total_tokens=int(rule.get("tokens") or 0),
                    scope_model=rule.get("scope_model"),
                    period_type=period_type,
                    expires_at=period_end,
                    source="auto",
                    rule_id=str(rule.get("rule_id")),
                    period_start=period_id,
                    note="auto grant",
                )
                granted += 1
            except Exception:
                continue
        return granted

    def consume(
        self,
        connection: sqlite3.Connection,
        tenant_id: str,
        model_id: str | None,
        gross_charge_micros: int,
        total_tokens: int,
        prices: dict[str, Any],
    ) -> tuple[int, int]:
        """Consume active allowances inside an open transaction.

        Returns (free_micros, free_tokens). Earliest expiry is consumed first.
        """
        self._expire_due(connection, tenant_id)
        rows = connection.execute(
            "SELECT * FROM free_allowance_grants WHERE tenant_id = ? AND status = 'active'"
            " AND (scope_model IS NULL OR scope_model = ?)"
            " ORDER BY (expires_at IS NULL), expires_at ASC, created_at ASC, id ASC",
            (tenant_id, model_id or ""),
        ).fetchall()
        remaining_charge = int(gross_charge_micros)
        remaining_tokens = int(total_tokens)
        free_micros = 0
        free_tokens = 0
        for row in rows:
            if remaining_charge <= 0:
                break
            kind = row["kind"]
            if kind == "amount":
                available = int(row["total_micros"]) - int(row["used_micros"])
                if available <= 0:
                    continue
                use = min(available, remaining_charge)
                new_used = int(row["used_micros"]) + use
                status = "exhausted" if new_used >= int(row["total_micros"]) else "active"
                connection.execute(
                    "UPDATE free_allowance_grants SET used_micros = ?, status = ? WHERE id = ?",
                    (new_used, status, row["id"]),
                )
                free_micros += use
                remaining_charge -= use
            else:
                available_tokens = int(row["total_tokens"]) - int(row["used_tokens"])
                if available_tokens <= 0 or remaining_tokens <= 0:
                    continue
                use_tokens = min(available_tokens, remaining_tokens)
                # Offset proportionally to token share of this charge.
                coverage = remaining_charge if use_tokens >= remaining_tokens else max(
                    0, int(round(gross_charge_micros * use_tokens / max(1, total_tokens)))
                )
                coverage = min(coverage, remaining_charge)
                new_used = int(row["used_tokens"]) + use_tokens
                status = "exhausted" if new_used >= int(row["total_tokens"]) else "active"
                connection.execute(
                    "UPDATE free_allowance_grants SET used_tokens = ?, status = ? WHERE id = ?",
                    (new_used, status, row["id"]),
                )
                free_tokens += use_tokens
                free_micros += coverage
                remaining_charge -= coverage
                remaining_tokens -= use_tokens
        return free_micros, free_tokens
