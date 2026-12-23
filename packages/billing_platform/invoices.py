"""Billing periods, immutable statements and invoice requests (017 US4)."""

from __future__ import annotations

import csv
import datetime
import io
import json
import uuid
from typing import Any

from billing_platform.auth import BillingError
from billing_platform.store import BillingStore, now
from billing_platform.wallet import period_id_for, period_window


class InvoiceService:
    def __init__(self, store: BillingStore) -> None:
        self.store = store

    def _tz(self) -> str:
        return str(self.store.config().get("billing_timezone") or "")

    def ensure_period(self, period_id: str) -> dict[str, Any]:
        tz = self._tz()
        window_start, window_end = period_window(period_id, tz)
        currency = self.store.default_tenant()["currency"]
        with self.store.tx() as connection:
            row = connection.execute(
                "SELECT * FROM billing_periods WHERE id = ?", (period_id,)
            ).fetchone()
            if row is None:
                connection.execute(
                    "INSERT INTO billing_periods (id, period_start, period_end, status, currency)"
                    " VALUES (?, ?, ?, 'open', ?)",
                    (period_id, window_start, window_end, currency),
                )
                row = connection.execute(
                    "SELECT * FROM billing_periods WHERE id = ?", (period_id,)
                ).fetchone()
        return dict(row)

    def current_period_id(self, moment: datetime.datetime | None = None) -> str:
        current = moment or datetime.datetime.now(datetime.UTC)
        return period_id_for(current, self._tz())

    def period_for_request(self, moment: datetime.datetime | None = None) -> tuple[str, bool]:
        """Return (period_id, late) for a request starting at `moment`.

        If the request's natural month is already closed, assign the next open
        period and mark it as late (never mutate a closed statement).
        """
        current = moment or datetime.datetime.now(datetime.UTC)
        period_id = period_id_for(current, self._tz())
        self.ensure_period(period_id)
        with self.store._connect() as connection:
            row = connection.execute(
                "SELECT status FROM billing_periods WHERE id = ?", (period_id,)
            ).fetchone()
        if row is not None and row["status"] == "closed":
            year, month = (int(p) for p in period_id.split("-"))
            next_month = datetime.datetime(year + (month // 12), (month % 12) + 1, 1,
                                           tzinfo=datetime.UTC)
            next_id = next_month.strftime("%Y-%m")
            self.ensure_period(next_id)
            return next_id, True
        return period_id, False

    def close_period(
        self,
        period_id: str | None,
        *,
        actor_member_id: str | None = None,
        moment: datetime.datetime | None = None,
    ) -> dict[str, Any]:
        tz = self._tz()
        if period_id is None:
            current = moment or datetime.datetime.now(datetime.UTC)
            prev = current.replace(day=1) - datetime.timedelta(days=1)
            period_id = period_id_for(prev, tz)
        period = self.ensure_period(period_id)
        window_start, window_end = period["period_start"], period["period_end"]
        if period["status"] == "closed":
            with self.store._connect() as connection:
                rows = connection.execute(
                    "SELECT * FROM billing_statements WHERE period_id = ? ORDER BY tenant_id",
                    (period_id,),
                ).fetchall()
            return {"ok": True, "duplicate": True, "period_id": period_id,
                    "statements": [self._statement_payload(dict(row)) for row in rows]}

        tenants = sorted(row["id"] for row in self._tenant_rows())
        statements: list[dict[str, Any]] = []
        with self.store.tx() as connection:
            connection.execute(
                "UPDATE billing_periods SET status = 'closed', closed_at = ?, closed_by = ? WHERE id = ?",
                (now(), actor_member_id, period_id),
            )
            for tenant_id in tenants:
                existing = connection.execute(
                    "SELECT * FROM billing_statements WHERE tenant_id = ? AND period_id = ?",
                    (tenant_id, period_id),
                ).fetchone()
                if existing is not None:
                    statements.append(self._statement_payload(dict(existing)))
                    continue
                currency = connection.execute(
                    "SELECT currency FROM wallets WHERE tenant_id = ?", (tenant_id,)
                ).fetchone()["currency"]
                charges = connection.execute(
                    "SELECT * FROM billing_charges WHERE tenant_id = ? AND period_start = ?"
                    " AND status = 'settled' ORDER BY created_at",
                    (tenant_id, period_id),
                ).fetchall()
                refunds = connection.execute(
                    "SELECT * FROM refunds WHERE tenant_id = ? AND status = 'completed'"
                    " AND created_at >= ? AND created_at < ?",
                    (tenant_id, window_start, window_end),
                ).fetchall()
                adjustments = connection.execute(
                    "SELECT * FROM wallet_ledger WHERE tenant_id = ? AND entry_type = 'adjust'"
                    " AND created_at >= ? AND created_at < ?",
                    (tenant_id, window_start, window_end),
                ).fetchall()
                charge_total = sum(int(row["charge_micros"] or 0) for row in charges)
                refund_total = sum(int(row["amount_micros"] or 0) for row in refunds)
                adjust_total = sum(int(row["amount_micros"] or 0) for row in adjustments)
                billable = max(0, charge_total - refund_total + adjust_total)
                details = self._details(charges)
                differences = self._differences(
                    connection, tenant_id, window_start, window_end, charges, refunds, adjustments,
                    charge_total, refund_total, adjust_total,
                )
                statement_id = uuid.uuid4().hex
                connection.execute(
                    "INSERT INTO billing_statements"
                    " (id, tenant_id, period_id, currency, status, charge_total_micros,"
                    " refund_total_micros, adjust_total_micros, billable_micros, details_json,"
                    " differences_json, window_start, window_end, generated_at)"
                    " VALUES (?, ?, ?, ?, 'closed', ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (
                        statement_id, tenant_id, period_id, currency, charge_total, refund_total,
                        adjust_total, billable, json.dumps(details, ensure_ascii=False),
                        json.dumps(differences, ensure_ascii=False), window_start, window_end, now(),
                    ),
                )
                row = connection.execute(
                    "SELECT * FROM billing_statements WHERE id = ?", (statement_id,)
                ).fetchone()
                statements.append(self._statement_payload(dict(row)))
        self.store.audit(None, actor_member_id, "period.close", {"period_id": period_id, "tenants": len(statements)})
        return {"ok": True, "duplicate": False, "period_id": period_id, "statements": statements}

    def _tenant_rows(self):
        with self.store._connect() as connection:
            return connection.execute("SELECT id FROM tenants ORDER BY id").fetchall()

    def _details(self, charges: list[Any]) -> dict[str, Any]:
        by_key: dict[str, int] = {}
        by_model: dict[str, dict[str, int]] = {}
        by_date: dict[str, int] = {}
        rows: list[dict[str, Any]] = []
        late_settlements: list[dict[str, Any]] = []
        for row in charges:
            amount = int(row["charge_micros"] or 0)
            key_label = row["key_id"] or "local"
            model = row["model_resolved"] or row["model_requested"] or ""
            date_label = str(row["settled_at"] or row["created_at"])[:10]
            late = bool(row["late_settle"]) if "late_settle" in row.keys() else False  # noqa: SIM118
            by_key[key_label] = by_key.get(key_label, 0) + amount
            current = by_model.setdefault(
                model,
                {"model": model, "requests": 0, "input_tokens": 0, "output_tokens": 0, "charge_micros": 0},
            )
            current["requests"] += 1
            current["input_tokens"] += int(row["input_tokens"] or 0)
            current["output_tokens"] += int(row["output_tokens"] or 0)
            current["charge_micros"] += amount
            by_date[date_label] = by_date.get(date_label, 0) + amount
            rows.append(
                {
                    "request_id": row["request_id"],
                    "key_id": key_label,
                    "model": model,
                    "input_tokens": row["input_tokens"],
                    "output_tokens": row["output_tokens"],
                    "cached_tokens": row["cached_tokens"],
                    "reasoning_tokens": row["reasoning_tokens"],
                    "charge_micros": amount,
                    "free_used_micros": int(row["free_used_micros"] or 0),
                    "late": late,
                    "created_at": row["created_at"],
                    "settled_at": row["settled_at"],
                }
            )
            if late:
                late_settlements.append(
                    {
                        "request_id": row["request_id"],
                        "model": model,
                        "charge_micros": amount,
                        "settled_at": row["settled_at"],
                    }
                )
        details: dict[str, Any] = {
            "by_key": [{"key_id": key, "charge_micros": value} for key, value in sorted(by_key.items())],
            "by_model": [by_model[key] for key in sorted(by_model)],
            "by_date": [{"date": key, "charge_micros": value} for key, value in sorted(by_date.items())],
            "rows": rows,
            "late_settlements": late_settlements,
            "notes": (
                [
                    f"in-flight settlements from closed periods assigned here: {len(late_settlements)}"
                ]
                if late_settlements
                else []
            ),
        }
        return details

    def _differences(
        self, connection, tenant_id: str, window_start: str, window_end: str,
        charges, refunds, adjustments,
        charge_total: int, refund_total: int, adjust_total: int,
    ) -> list[dict[str, Any]]:
        differences: list[dict[str, Any]] = []
        request_ids = [row["request_id"] for row in charges]
        ledger_charge_total = 0
        if request_ids:
            placeholders = ",".join("?" for _ in request_ids)
            ledger_charge_total = int(
                connection.execute(
                    f"SELECT COALESCE(SUM(amount_micros),0) FROM wallet_ledger"
                    f" WHERE tenant_id = ? AND entry_type = 'charge' AND ref_id IN ({placeholders})",
                    [tenant_id, *request_ids],
                ).fetchone()[0]
            )
        if ledger_charge_total != charge_total:
            differences.append(
                {"type": "charge_mismatch", "statement_micros": charge_total, "ledger_micros": ledger_charge_total}
            )
        refund_ids = [row["id"] for row in refunds]
        ledger_refund_total = 0
        if refund_ids:
            placeholders = ",".join("?" for _ in refund_ids)
            ledger_refund_total = int(
                connection.execute(
                    f"SELECT COALESCE(SUM(amount_micros),0) FROM wallet_ledger"
                    f" WHERE tenant_id = ? AND entry_type = 'refund' AND ref_id IN ({placeholders})",
                    [tenant_id, *refund_ids],
                ).fetchone()[0]
            )
        # Refunds that spilled into debt are not "refund" ledger rows; compare only wallet-deducted part.
        if ledger_refund_total > refund_total:
            differences.append(
                {"type": "refund_mismatch", "statement_micros": refund_total, "ledger_micros": ledger_refund_total}
            )
        ledger_adjust_total = int(
            connection.execute(
                "SELECT COALESCE(SUM(amount_micros),0) FROM wallet_ledger"
                " WHERE tenant_id = ? AND entry_type = 'adjust' AND created_at >= ? AND created_at < ?",
                (tenant_id, window_start, window_end),
            ).fetchone()[0]
        )
        if ledger_adjust_total != adjust_total:
            differences.append(
                {"type": "adjust_mismatch", "statement_micros": adjust_total, "ledger_micros": ledger_adjust_total}
            )
        return differences

    def _statement_payload(self, row: dict[str, Any]) -> dict[str, Any]:
        payload = dict(row)
        for field in ("details_json", "differences_json"):
            try:
                payload[field.replace("_json", "")] = json.loads(payload.pop(field))
            except (TypeError, json.JSONDecodeError):
                payload[field.replace("_json", "")] = {}
        return payload

    # ---- queries -------------------------------------------------------
    def list_statements(self, tenant_id: str, *, period_id: str | None = None) -> list[dict[str, Any]]:
        clauses = ["tenant_id = ?"]
        values: list[Any] = [tenant_id]
        if period_id:
            clauses.append("period_id = ?")
            values.append(period_id)
        with self.store._connect() as connection:
            rows = connection.execute(
                f"SELECT * FROM billing_statements WHERE {' AND '.join(clauses)}"
                " ORDER BY period_id DESC, generated_at DESC",
                values,
            ).fetchall()
        return [self._statement_payload(dict(row)) for row in rows]

    def get_statement(self, tenant_id: str, statement_id: str) -> dict[str, Any]:
        with self.store._connect() as connection:
            row = connection.execute(
                "SELECT * FROM billing_statements WHERE id = ? AND tenant_id = ?",
                (statement_id, tenant_id),
            ).fetchone()
        if row is None:
            raise BillingError("statement not found", status_code=404)
        return self._statement_payload(dict(row))

    def internal_summary(self, tenant_id: str, statement_id: str) -> dict[str, Any]:
        """Platform-admin-only supplier cost and margin summary for a statement."""
        statement = self.get_statement(tenant_id, statement_id)
        with self.store._connect() as connection:
            rows = connection.execute(
                "SELECT * FROM billing_charges WHERE tenant_id = ? AND period_start = ?"
                " AND status = 'settled'",
                (tenant_id, statement["period_id"]),
            ).fetchall()
        cost_total = sum(int(row["cost_micros"] or 0) for row in rows)
        margin_total = sum(int(row["margin_micros"] or 0) for row in rows)
        return {
            "tenant_id": tenant_id,
            "period_id": statement["period_id"],
            "cost_total_micros": cost_total,
            "margin_total_micros": margin_total,
            "charges": len(rows),
        }

    def export_statement(self, tenant_id: str, statement_id: str, fmt: str = "csv") -> tuple[str, str]:
        statement = self.get_statement(tenant_id, statement_id)
        details = statement.get("details") or {}
        rows = details.get("rows") or []
        if fmt == "csv":
            buffer = io.StringIO()
            writer = csv.writer(buffer)
            writer.writerow([
                "request_id", "key_id", "model", "input_tokens", "output_tokens",
                "cached_tokens", "reasoning_tokens", "charge_micros",
                "free_used_micros", "late", "created_at", "settled_at",
            ])
            for item in rows:
                writer.writerow([
                    item.get("request_id"), item.get("key_id"), item.get("model"),
                    item.get("input_tokens"), item.get("output_tokens"),
                    item.get("cached_tokens"), item.get("reasoning_tokens"),
                    item.get("charge_micros"), item.get("free_used_micros"),
                    item.get("late"), item.get("created_at"), item.get("settled_at"),
                ])
            return "\ufeff" + buffer.getvalue(), "text/csv; charset=utf-8"
        lines = [
            f"# Statement {statement['id']}",
            f"- Period: {statement['period_id']}",
            f"- Currency: {statement['currency']}",
            f"- Charges: {statement['charge_total_micros']} micros",
            f"- Refunds: {statement['refund_total_micros']} micros",
            f"- Adjustments: {statement['adjust_total_micros']} micros",
            f"- Billable: {statement['billable_micros']} micros",
            "",
            "| request | key | model | charge_micros |",
            "|---|---|---|---|",
        ]
        for item in rows:
            lines.append(
                f"| {item.get('request_id')} | {item.get('key_id')} | {item.get('model')} | {item.get('charge_micros')} |"
            )
        return "\n".join(lines) + "\n", "text/markdown; charset=utf-8"

    # ---- invoice requests ---------------------------------------------
    def list_invoices(self, tenant_id: str, *, statement_id: str | None = None) -> list[dict[str, Any]]:
        clauses = ["tenant_id = ?"]
        values: list[Any] = [tenant_id]
        if statement_id:
            clauses.append("statement_id = ?")
            values.append(statement_id)
        with self.store._connect() as connection:
            rows = connection.execute(
                f"SELECT * FROM invoice_requests WHERE {' AND '.join(clauses)}"
                " ORDER BY created_at DESC",
                values,
            ).fetchall()
        return [dict(row) for row in rows]

    def create_invoice_request(
        self,
        tenant_id: str,
        *,
        statement_id: str,
        amount_micros: int,
        requested_by_member_id: str | None = None,
        note: str = "",
    ) -> dict[str, Any]:
        amount = int(amount_micros)
        if amount <= 0:
            raise BillingError("amount_micros must be positive", status_code=400)
        statement = self.get_statement(tenant_id, statement_id)
        invoice_id = uuid.uuid4().hex
        stamp = now()
        with self.store.tx() as connection:
            existing = connection.execute(
                "SELECT COALESCE(SUM(amount_micros),0) FROM invoice_requests"
                " WHERE tenant_id = ? AND statement_id = ? AND status IN ('requested','issued')",
                (tenant_id, statement_id),
            ).fetchone()[0]
            if int(existing) + amount > int(statement["billable_micros"]):
                raise BillingError("invoice amount exceeds billable amount", status_code=400, code="invoice_amount_exceeded")
            connection.execute(
                "INSERT INTO invoice_requests"
                " (id, tenant_id, statement_id, amount_micros, status, requested_by_member_id,"
                " note, created_at, updated_at)"
                " VALUES (?, ?, ?, ?, 'requested', ?, ?, ?, ?)",
                (invoice_id, tenant_id, statement_id, amount, requested_by_member_id, (note or "")[:500], stamp, stamp),
            )
            row = connection.execute(
                "SELECT * FROM invoice_requests WHERE id = ?", (invoice_id,)
            ).fetchone()
        self.store.audit(tenant_id, requested_by_member_id, "invoice.request", {"statement_id": statement_id, "amount_micros": amount})
        return dict(row)

    def update_invoice(
        self,
        tenant_id: str,
        invoice_id: str,
        *,
        status: str | None = None,
        note: str | None = None,
        operator_member_id: str | None = None,
        void_reason: str | None = None,
    ) -> dict[str, Any]:
        with self.store.tx() as connection:
            row = connection.execute(
                "SELECT * FROM invoice_requests WHERE id = ? AND tenant_id = ?",
                (invoice_id, tenant_id),
            ).fetchone()
            if row is None:
                raise BillingError("invoice not found", status_code=404)
            current = row["status"]
            if status is not None:
                if status not in {"issued", "void", "requested"}:
                    raise BillingError("invalid invoice status", status_code=400)
                allowed = {
                    "requested": {"issued", "void"},
                    "issued": {"void"},
                    "void": set(),
                }[current]
                if status != current and status not in allowed:
                    raise BillingError(f"cannot transition invoice from {current} to {status}", status_code=409)
            new_status = status or current
            connection.execute(
                "UPDATE invoice_requests SET status = ?, note = COALESCE(?, note),"
                " issued_at = CASE WHEN ? = 'issued' THEN COALESCE(issued_at, ?) ELSE issued_at END,"
                " issued_by_member_id = CASE WHEN ? = 'issued' THEN ? ELSE issued_by_member_id END,"
                " void_reason = COALESCE(?, void_reason), updated_at = ? WHERE id = ?",
                (
                    new_status, note, new_status, now(), new_status, operator_member_id,
                    void_reason, now(), invoice_id,
                ),
            )
            updated = connection.execute(
                "SELECT * FROM invoice_requests WHERE id = ?", (invoice_id,)
            ).fetchone()
        self.store.audit(tenant_id, operator_member_id, "invoice.update", {"invoice_id": invoice_id, "status": new_status})
        return dict(updated)
