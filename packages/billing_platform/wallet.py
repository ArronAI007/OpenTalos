"""Wallet, ledger, reservations and settlement (017 US2)."""

from __future__ import annotations

import datetime
import sqlite3
import uuid
from typing import Any, Callable

from billing_platform.auth import BillingError
from billing_platform.money import charge_micros, idempotency_key, usd_to_micros
from billing_platform.store import BillingStore, now

LEDGER_TYPES = (
    "deposit", "reserve", "release", "charge", "refund", "adjust", "debt", "repay",
)


def period_id_for(moment: datetime.datetime, tz_name: str) -> str:
    if tz_name:
        try:
            from zoneinfo import ZoneInfo

            moment = moment.astimezone(ZoneInfo(tz_name))
        except Exception:
            pass
    return moment.strftime("%Y-%m")


def period_window(period_id: str, tz_name: str) -> tuple[str, str]:
    """Return UTC ISO [start, end) for a YYYY-MM period in the billing timezone."""
    year, month = (int(part) for part in period_id.split("-"))
    tz = datetime.timezone.utc
    if tz_name:
        try:
            from zoneinfo import ZoneInfo

            tz = ZoneInfo(tz_name)
        except Exception:
            pass
    start = datetime.datetime(year, month, 1, tzinfo=tz)
    if month == 12:
        end = datetime.datetime(year + 1, 1, 1, tzinfo=tz)
    else:
        end = datetime.datetime(year, month + 1, 1, tzinfo=tz)
    return (
        start.astimezone(datetime.timezone.utc).replace(microsecond=0).isoformat(),
        end.astimezone(datetime.timezone.utc).replace(microsecond=0).isoformat(),
    )


class WalletService:
    def __init__(self, store: BillingStore) -> None:
        self.store = store

    # ---- reads ---------------------------------------------------------
    def get_wallet(self, tenant_id: str) -> dict[str, Any]:
        with self.store._connect() as connection:
            row = connection.execute(
                "SELECT * FROM wallets WHERE tenant_id = ?", (tenant_id,)
            ).fetchone()
        if row is None:
            raise BillingError("wallet not found", status_code=404)
        payload = dict(row)
        payload["available_micros"] = int(payload["balance_micros"]) - int(payload["frozen_micros"])
        return payload

    def ledger(
        self,
        tenant_id: str,
        *,
        limit: int = 50,
        entry_type: str | None = None,
        ref_type: str | None = None,
    ) -> list[dict[str, Any]]:
        clauses = ["tenant_id = ?"]
        values: list[Any] = [tenant_id]
        if entry_type:
            clauses.append("entry_type = ?")
            values.append(entry_type)
        if ref_type:
            clauses.append("ref_type = ?")
            values.append(ref_type)
        values.append(max(1, min(int(limit), 500)))
        with self.store._connect() as connection:
            rows = connection.execute(
                f"SELECT * FROM wallet_ledger WHERE {' AND '.join(clauses)}"
                " ORDER BY created_at DESC, rowid DESC LIMIT ?",
                values,
            ).fetchall()
        return [dict(row) for row in rows]

    def _append_ledger(
        self,
        connection: sqlite3.Connection,
        *,
        tenant_id: str,
        entry_type: str,
        amount_micros: int,
        currency: str,
        ref_type: str | None,
        ref_id: str | None,
        key: str,
        operator_member_id: str | None = None,
        note: str | None = None,
    ) -> bool:
        if entry_type not in LEDGER_TYPES:
            raise ValueError(f"invalid ledger entry type: {entry_type}")
        if amount_micros == 0 and entry_type not in {"reserve", "release"}:
            return False
        existing = connection.execute(
            "SELECT 1 FROM wallet_ledger WHERE idempotency_key = ?", (key,)
        ).fetchone()
        if existing is not None:
            return False
        connection.execute(
            "INSERT INTO wallet_ledger"
            " (id, tenant_id, entry_type, amount_micros, currency, ref_type, ref_id,"
            " idempotency_key, operator_member_id, note, created_at)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                uuid.uuid4().hex, tenant_id, entry_type, int(amount_micros), currency,
                ref_type, ref_id, key, operator_member_id,
                (note or "")[:200] or None, now(),
            ),
        )
        return True

    def _wallet_row(self, connection: sqlite3.Connection, tenant_id: str) -> sqlite3.Row:
        row = connection.execute(
            "SELECT * FROM wallets WHERE tenant_id = ?", (tenant_id,)
        ).fetchone()
        if row is None:
            raise BillingError("wallet not found", status_code=404)
        return row

    # ---- adjustments ---------------------------------------------------
    def adjust(
        self,
        tenant_id: str,
        *,
        amount_micros: int,
        direction: str,
        reason: str,
        operator_member_id: str | None = None,
        idempotency: str | None = None,
        ref_type: str = "adjust",
        ref_id: str | None = None,
    ) -> dict[str, Any]:
        amount = int(amount_micros)
        if amount <= 0:
            raise BillingError("amount_micros must be positive", status_code=400)
        if direction not in {"credit", "debit"}:
            raise BillingError("direction must be credit or debit", status_code=400)
        if not (reason or "").strip():
            raise BillingError("reason is required", status_code=400)
        signed = amount if direction == "credit" else -amount
        key = idempotency_key("adjust", idempotency or uuid.uuid4().hex)
        with self.store.tx() as connection:
            wallet = self._wallet_row(connection, tenant_id)
            existing = connection.execute(
                "SELECT * FROM wallet_ledger WHERE idempotency_key = ?", (key,)
            ).fetchone()
            if existing is not None:
                return {"ok": True, "duplicate": True, "entry": dict(existing)}
            new_balance = int(wallet["balance_micros"]) + signed
            if new_balance < int(wallet["frozen_micros"]) or new_balance < 0:
                raise BillingError("insufficient balance", status_code=400, code="insufficient_balance")
            connection.execute(
                "UPDATE wallets SET balance_micros = ?, updated_at = ? WHERE tenant_id = ?",
                (new_balance, now(), tenant_id),
            )
            self._append_ledger(
                connection, tenant_id=tenant_id, entry_type="adjust",
                amount_micros=signed, currency=wallet["currency"],
                ref_type=ref_type, ref_id=ref_id or (idempotency or ""), key=key,
                operator_member_id=operator_member_id, note=reason,
            )
            entry = connection.execute(
                "SELECT * FROM wallet_ledger WHERE idempotency_key = ?", (key,)
            ).fetchone()
        self.store.audit(
            tenant_id, operator_member_id, "wallet.adjust",
            {"direction": direction, "amount_micros": amount, "reason": reason[:200]},
        )
        return {"ok": True, "duplicate": False, "entry": dict(entry)}

    # ---- deposit / repayment -------------------------------------------
    def deposit(
        self,
        tenant_id: str,
        *,
        amount_micros: int,
        ref_id: str,
        operator_member_id: str | None = None,
        note: str | None = None,
    ) -> dict[str, Any]:
        amount = int(amount_micros)
        if amount <= 0:
            raise BillingError("amount_micros must be positive", status_code=400)
        deposit_key = idempotency_key("deposit", ref_id)
        repay_key = idempotency_key("repay", ref_id)
        with self.store.tx() as connection:
            wallet = self._wallet_row(connection, tenant_id)
            existing = connection.execute(
                "SELECT 1 FROM wallet_ledger WHERE idempotency_key IN (?, ?)",
                (deposit_key, repay_key),
            ).fetchone()
            if existing is not None:
                return {"ok": True, "duplicate": True}
            debt = int(wallet["debt_micros"])
            repay = min(debt, amount)
            deposit = amount - repay
            new_debt = debt - repay
            new_balance = int(wallet["balance_micros"]) + deposit
            connection.execute(
                "UPDATE wallets SET balance_micros = ?, debt_micros = ?, updated_at = ?"
                " WHERE tenant_id = ?",
                (new_balance, new_debt, now(), tenant_id),
            )
            if repay > 0:
                self._append_ledger(
                    connection, tenant_id=tenant_id, entry_type="repay",
                    amount_micros=repay, currency=wallet["currency"],
                    ref_type="payment_order", ref_id=ref_id, key=repay_key,
                    operator_member_id=operator_member_id, note="deposit repays debt",
                )
            if deposit > 0:
                self._append_ledger(
                    connection, tenant_id=tenant_id, entry_type="deposit",
                    amount_micros=deposit, currency=wallet["currency"],
                    ref_type="payment_order", ref_id=ref_id, key=deposit_key,
                    operator_member_id=operator_member_id, note=note,
                )
            wallet = dict(self._wallet_row(connection, tenant_id))
        return {"ok": True, "duplicate": False, "repaid_micros": repay, "deposited_micros": deposit,
                "wallet": {**wallet, "available_micros": int(wallet["balance_micros"]) - int(wallet["frozen_micros"])}}

    def refund_to_wallet(
        self,
        tenant_id: str,
        *,
        amount_micros: int,
        refund_id: str,
        operator_member_id: str | None = None,
    ) -> dict[str, Any]:
        amount = int(amount_micros)
        key = idempotency_key("refund", refund_id)
        debt_key = idempotency_key("debt", refund_id)
        with self.store.tx() as connection:
            wallet = self._wallet_row(connection, tenant_id)
            existing = connection.execute(
                "SELECT 1 FROM wallet_ledger WHERE idempotency_key IN (?, ?)",
                (key, debt_key),
            ).fetchone()
            if existing is not None:
                return {"ok": True, "duplicate": True}
            available = int(wallet["balance_micros"]) - int(wallet["frozen_micros"])
            deducted = min(max(0, available), amount)
            shortfall = amount - deducted
            new_balance = int(wallet["balance_micros"]) - deducted
            new_debt = int(wallet["debt_micros"]) + shortfall
            connection.execute(
                "UPDATE wallets SET balance_micros = ?, debt_micros = ?, updated_at = ?"
                " WHERE tenant_id = ?",
                (new_balance, new_debt, now(), tenant_id),
            )
            if deducted > 0:
                self._append_ledger(
                    connection, tenant_id=tenant_id, entry_type="refund",
                    amount_micros=deducted, currency=wallet["currency"],
                    ref_type="refund", ref_id=refund_id, key=key,
                    operator_member_id=operator_member_id, note="order refund to wallet",
                )
            if shortfall > 0:
                self._append_ledger(
                    connection, tenant_id=tenant_id, entry_type="debt",
                    amount_micros=shortfall, currency=wallet["currency"],
                    ref_type="refund", ref_id=refund_id, key=debt_key,
                    operator_member_id=operator_member_id, note="refund shortfall debt",
                )
        return {"ok": True, "duplicate": False, "deducted_micros": deducted, "debt_added_micros": shortfall}

    # ---- charge reservation lifecycle ----------------------------------
    def reserve(
        self,
        *,
        tenant_id: str,
        key_id: str | None,
        model_requested: str,
        model_resolved: str | None,
        request_id: str,
        snapshot: dict[str, Any],
        estimated_micros: int,
        reserved_micros: int,
        period_start: str,
        currency: str | None = None,
        late: bool = False,
    ) -> dict[str, Any]:
        import json

        charge_id = uuid.uuid4().hex
        with self.store.tx() as connection:
            existing = connection.execute(
                "SELECT * FROM billing_charges WHERE request_id = ?", (request_id,)
            ).fetchone()
            if existing is not None:
                return dict(existing)
            wallet = self._wallet_row(connection, tenant_id)
            reserved = max(0, int(reserved_micros))
            available = int(wallet["balance_micros"]) - int(wallet["frozen_micros"])
            if reserved > available:
                raise BillingError("insufficient balance", status_code=402, code="insufficient_balance")
            connection.execute(
                "INSERT OR IGNORE INTO billing_charges"
                " (id, request_id, tenant_id, key_id, model_requested, model_resolved,"
                " period_start, price_snapshot, estimated_micros, reserved_micros, status, late_settle, created_at)"
                " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'reserved', ?, ?)",
                (
                    charge_id, request_id, tenant_id, key_id, model_requested, model_resolved,
                    period_start, json.dumps(snapshot, ensure_ascii=False), int(estimated_micros),
                    reserved, int(bool(late)), now(),
                ),
            )
            if reserved > 0:
                connection.execute(
                    "UPDATE wallets SET frozen_micros = frozen_micros + ?, updated_at = ?"
                    " WHERE tenant_id = ?",
                    (reserved, now(), tenant_id),
                )
                self._append_ledger(
                    connection, tenant_id=tenant_id, entry_type="reserve",
                    amount_micros=reserved, currency=currency or wallet["currency"],
                    ref_type="request", ref_id=request_id,
                    key=idempotency_key("reserve", request_id),
                )
            row = connection.execute(
                "SELECT * FROM billing_charges WHERE request_id = ?", (request_id,)
            ).fetchone()
        return dict(row)

    def settle(
        self,
        charge_id: str,
        *,
        input_tokens: int = 0,
        output_tokens: int = 0,
        cached_tokens: int = 0,
        reasoning_tokens: int = 0,
        cost_micros: int = 0,
        allowance_consumer: Callable[[sqlite3.Connection, int, str | None, int, int, dict[str, Any]], tuple[int, int]] | None = None,
        alerts_hook: Callable[[str], None] | None = None,
    ) -> dict[str, Any]:
        import json

        with self.store.tx() as connection:
            row = connection.execute(
                "SELECT * FROM billing_charges WHERE id = ?", (charge_id,)
            ).fetchone()
            if row is None:
                raise BillingError("billing charge not found", status_code=404)
            if row["status"] == "settled":
                return dict(row)
            if row["status"] == "released":
                return dict(row)
            snapshot = json.loads(row["price_snapshot"])
            prices = snapshot.get("prices") or {}
            gross = charge_micros(
                input_tokens=input_tokens, output_tokens=output_tokens,
                cached_tokens=cached_tokens, reasoning_tokens=reasoning_tokens,
                prices=prices,
            )
            free_micros = 0
            free_tokens = 0
            if allowance_consumer is not None and gross > 0:
                free_micros, free_tokens = allowance_consumer(
                    connection, row["tenant_id"], row["model_resolved"] or row["model_requested"],
                    gross, int(input_tokens) + int(output_tokens), prices,
                )
                free_micros = min(gross, max(0, int(free_micros)))
            customer_charge = max(0, gross - free_micros)
            reserved = int(row["reserved_micros"])
            wallet = self._wallet_row(connection, row["tenant_id"])
            available = int(wallet["balance_micros"]) - int(wallet["frozen_micros"])
            self_pay = customer_charge
            shortfall = 0
            if self_pay > available + reserved:
                # Keep invariant: no negative balance; record shortfall as debt.
                max_charge = available + reserved
                shortfall = self_pay - max_charge
                self_pay = max_charge
            new_balance = int(wallet["balance_micros"]) - self_pay
            new_frozen = max(0, int(wallet["frozen_micros"]) - reserved)
            new_debt = int(wallet["debt_micros"]) + shortfall
            if new_balance < new_frozen or new_balance < 0 or new_frozen < 0:
                raise BillingError("wallet invariant violation", status_code=409)
            connection.execute(
                "UPDATE wallets SET balance_micros = ?, frozen_micros = ?, debt_micros = ?,"
                " lifetime_spent_micros = lifetime_spent_micros + ?, updated_at = ?"
                " WHERE tenant_id = ?",
                (new_balance, new_frozen, new_debt, customer_charge, now(), row["tenant_id"]),
            )
            if reserved > 0:
                self._append_ledger(
                    connection, tenant_id=row["tenant_id"], entry_type="release",
                    amount_micros=reserved, currency=wallet["currency"],
                    ref_type="request", ref_id=row["request_id"],
                    key=idempotency_key("release", row["request_id"]),
                )
            if self_pay > 0:
                self._append_ledger(
                    connection, tenant_id=row["tenant_id"], entry_type="charge",
                    amount_micros=self_pay, currency=wallet["currency"],
                    ref_type="request", ref_id=row["request_id"],
                    key=idempotency_key("settle", row["request_id"]),
                    note=f"charge {row['model_resolved'] or row['model_requested']}",
                )
            if shortfall > 0:
                self._append_ledger(
                    connection, tenant_id=row["tenant_id"], entry_type="debt",
                    amount_micros=shortfall, currency=wallet["currency"],
                    ref_type="request", ref_id=row["request_id"],
                    key=idempotency_key("debt", row["request_id"]),
                    note="settlement shortfall",
                )
            margin = customer_charge - int(cost_micros or 0)
            connection.execute(
                "UPDATE billing_charges SET status = 'settled', charge_micros = ?, cost_micros = ?,"
                " margin_micros = ?, free_used_micros = ?, free_used_tokens = ?,"
                " input_tokens = ?, output_tokens = ?, cached_tokens = ?, reasoning_tokens = ?,"
                " settled_at = ? WHERE id = ?",
                (
                    customer_charge, int(cost_micros or 0), margin, free_micros, free_tokens,
                    max(0, int(input_tokens)), max(0, int(output_tokens)),
                    max(0, int(cached_tokens)), max(0, int(reasoning_tokens)),
                    now(), charge_id,
                ),
            )
            updated = dict(
                connection.execute("SELECT * FROM billing_charges WHERE id = ?", (charge_id,)).fetchone()
            )
        if alerts_hook is not None:
            try:
                alerts_hook(row["tenant_id"])
            except Exception:  # noqa: BLE001 - alerts must never break billing
                pass
        return updated

    def release(self, charge_id: str) -> dict[str, Any]:
        with self.store.tx() as connection:
            row = connection.execute(
                "SELECT * FROM billing_charges WHERE id = ?", (charge_id,)
            ).fetchone()
            if row is None:
                raise BillingError("billing charge not found", status_code=404)
            if row["status"] in {"settled", "released"}:
                return dict(row)
            reserved = int(row["reserved_micros"])
            wallet = self._wallet_row(connection, row["tenant_id"])
            if reserved > 0:
                connection.execute(
                    "UPDATE wallets SET frozen_micros = MAX(0, frozen_micros - ?), updated_at = ?"
                    " WHERE tenant_id = ?",
                    (reserved, now(), row["tenant_id"]),
                )
                self._append_ledger(
                    connection, tenant_id=row["tenant_id"], entry_type="release",
                    amount_micros=reserved, currency=wallet["currency"],
                    ref_type="request", ref_id=row["request_id"],
                    key=idempotency_key("release", row["request_id"]),
                    note="reservation released",
                )
            connection.execute(
                "UPDATE billing_charges SET status = 'released', charge_micros = 0,"
                " cost_micros = 0, margin_micros = 0, released_at = ? WHERE id = ?",
                (now(), charge_id),
            )
            updated = dict(
                connection.execute("SELECT * FROM billing_charges WHERE id = ?", (charge_id,)).fetchone()
            )
        return updated

    # ---- verification --------------------------------------------------
    def verify_ledger(self, tenant_id: str) -> dict[str, Any]:
        wallet = self.get_wallet(tenant_id)
        balance = 0
        frozen = 0
        debt = 0
        with self.store._connect() as connection:
            rows = connection.execute(
                "SELECT * FROM wallet_ledger WHERE tenant_id = ? ORDER BY created_at ASC, rowid ASC",
                (tenant_id,),
            ).fetchall()
        for row in rows:
            amount = int(row["amount_micros"])
            kind = row["entry_type"]
            if kind == "deposit":
                balance += amount
            elif kind == "charge":
                balance -= amount
            elif kind == "refund":
                balance -= amount
            elif kind == "adjust":
                balance += amount
            elif kind == "reserve":
                frozen += amount
            elif kind == "release":
                frozen -= amount
            elif kind == "debt":
                debt += amount
            elif kind == "repay":
                debt -= amount
        expected = {"balance_micros": balance, "frozen_micros": frozen, "debt_micros": debt}
        actual = {
            "balance_micros": int(wallet["balance_micros"]),
            "frozen_micros": int(wallet["frozen_micros"]),
            "debt_micros": int(wallet["debt_micros"]),
        }
        differences = [
            {"field": key, "expected": expected[key], "actual": actual[key]}
            for key in expected if expected[key] != actual[key]
        ]
        return {"ok": not differences, "expected": expected, "actual": actual, "differences": differences}
