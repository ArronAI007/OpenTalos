"""Payment orders, pluggable providers, refunds and reconciliation (017 US5)."""

from __future__ import annotations

import csv
import datetime
import io
import json
import uuid
from dataclasses import dataclass
from typing import Any, Mapping, Protocol

from billing_platform.auth import BillingError
from billing_platform.store import BillingStore, now
from billing_platform.wallet import WalletService


class PaymentSignatureError(RuntimeError):
    pass


class PaymentPayloadError(RuntimeError):
    pass


class NotSupportedError(RuntimeError):
    pass


@dataclass(frozen=True)
class ProviderEvent:
    provider_event_id: str
    event_type: str
    amount_micros: int
    currency: str
    provider_order_id: str | None = None
    external_txn_id: str | None = None
    paid_at: str | None = None
    payload_summary: str = ""


class PaymentProvider(Protocol):
    name: str

    def create_order(self, order: dict[str, Any]) -> dict[str, Any]: ...

    def verify_callback(
        self, headers: Mapping[str, str], body: bytes
    ) -> ProviderEvent | None: ...

    def refund(self, order: dict[str, Any], amount_micros: int) -> dict[str, Any]: ...


class ManualProvider:
    name = "manual"

    def create_order(self, order: dict[str, Any]) -> dict[str, Any]:
        return {
            "provider_order_id": None,
            "redirect_url": None,
            "instructions": "线下转账/人工确认后由运营者确认到账",
        }

    def verify_callback(self, headers, body):
        raise PaymentPayloadError("manual provider does not accept online callbacks")

    def refund(self, order, amount_micros):
        return {"status": "manual", "message": "manual refund recorded"}


class ProviderRegistry:
    def __init__(self) -> None:
        self._providers: dict[str, PaymentProvider] = {}
        self.register(ManualProvider())

    def register(self, provider: PaymentProvider) -> None:
        self._providers[provider.name] = provider

    def get(self, name: str) -> PaymentProvider:
        provider = self._providers.get(name)
        if provider is None:
            raise BillingError("unknown payment method", status_code=400, code="unknown_payment_method")
        return provider

    def get_for_callback(self, name: str) -> PaymentProvider:
        provider = self._providers.get(name)
        if provider is None:
            raise BillingError("unknown payment provider", status_code=404)
        return provider

    def names(self) -> list[str]:
        return sorted(self._providers)


class PaymentService:
    def __init__(self, store: BillingStore, wallet: WalletService, providers: ProviderRegistry | None = None) -> None:
        self.store = store
        self.wallet = wallet
        self.providers = providers or ProviderRegistry()

    def _wallet_currency(self, tenant_id: str) -> str:
        return self.wallet.get_wallet(tenant_id)["currency"]

    def _expire_due(self, connection, tenant_id: str | None = None) -> None:
        stamp = now()
        if tenant_id:
            connection.execute(
                "UPDATE payment_orders SET status = 'expired', updated_at = ?"
                " WHERE tenant_id = ? AND status = 'pending' AND expires_at IS NOT NULL AND expires_at <= ?",
                (stamp, tenant_id, stamp),
            )
        else:
            connection.execute(
                "UPDATE payment_orders SET status = 'expired', updated_at = ?"
                " WHERE status = 'pending' AND expires_at IS NOT NULL AND expires_at <= ?",
                (stamp, stamp),
            )

    def create_order(
        self,
        tenant_id: str,
        *,
        amount_micros: int,
        method: str = "manual",
        note: str = "",
        actor_member_id: str | None = None,
    ) -> dict[str, Any]:
        amount = int(amount_micros)
        if amount <= 0:
            raise BillingError("amount_micros must be positive", status_code=400)
        provider = self.providers.get(method)
        currency = self._wallet_currency(tenant_id)
        config = self.store.config()
        ttl = int(config.get("order_ttl_seconds") or 86400)
        created = datetime.datetime.now(datetime.timezone.utc).replace(microsecond=0)
        expires = (created + datetime.timedelta(seconds=ttl)).isoformat()
        order_id = uuid.uuid4().hex
        order = {
            "id": order_id, "tenant_id": tenant_id, "amount_micros": amount,
            "currency": currency, "method": method, "status": "pending", "note": note,
        }
        provider_info = provider.create_order(order)
        with self.store.tx() as connection:
            self._expire_due(connection, tenant_id)
            connection.execute(
                "INSERT INTO payment_orders"
                " (id, tenant_id, amount_micros, currency, method, provider_order_id, status,"
                " created_by_member_id, note, created_at, expires_at, updated_at)"
                " VALUES (?, ?, ?, ?, ?, ?, 'pending', ?, ?, ?, ?, ?)",
                (
                    order_id, tenant_id, amount, currency, method,
                    provider_info.get("provider_order_id"), actor_member_id,
                    (note or "")[:200] or None, created.isoformat(), expires, now(),
                ),
            )
            row = connection.execute("SELECT * FROM payment_orders WHERE id = ?", (order_id,)).fetchone()
        order_payload = dict(row)
        order_payload.update({k: v for k, v in provider_info.items() if k not in order_payload})
        return order_payload

    def get_order(self, tenant_id: str, order_id: str) -> dict[str, Any]:
        with self.store._connect() as connection:
            row = connection.execute(
                "SELECT * FROM payment_orders WHERE id = ? AND tenant_id = ?",
                (order_id, tenant_id),
            ).fetchone()
        if row is None:
            raise BillingError("order not found", status_code=404)
        return dict(row)

    def list_orders(self, tenant_id: str, *, status: str | None = None, limit: int = 50) -> list[dict[str, Any]]:
        with self.store.tx() as connection:
            self._expire_due(connection, tenant_id)
        clauses = ["tenant_id = ?"]
        values: list[Any] = [tenant_id]
        if status:
            clauses.append("status = ?")
            values.append(status)
        values.append(max(1, min(limit, 200)))
        with self.store._connect() as connection:
            rows = connection.execute(
                f"SELECT * FROM payment_orders WHERE {' AND '.join(clauses)}"
                " ORDER BY created_at DESC, rowid DESC LIMIT ?",
                values,
            ).fetchall()
        return [dict(row) for row in rows]

    def confirm_order(
        self,
        tenant_id: str,
        order_id: str,
        *,
        external_txn_id: str,
        amount_micros: int | None = None,
        note: str = "",
        operator_member_id: str | None = None,
    ) -> dict[str, Any]:
        txn = (external_txn_id or "").strip()
        if not txn:
            raise BillingError("external_txn_id is required", status_code=400)
        with self.store.tx() as connection:
            self._expire_due(connection, tenant_id)
            row = connection.execute(
                "SELECT * FROM payment_orders WHERE id = ? AND tenant_id = ?",
                (order_id, tenant_id),
            ).fetchone()
            if row is None:
                raise BillingError("order not found", status_code=404)
            amount = int(row["amount_micros"])
            if amount_micros is not None and int(amount_micros) != amount:
                raise BillingError("amount does not match order", status_code=400, code="order_amount_mismatch")
            if row["status"] == "paid":
                if row["external_txn_id"] == txn:
                    return {"ok": True, "duplicate": True, "order": dict(row)}
                raise BillingError("order already paid", status_code=409)
            if row["status"] != "pending":
                raise BillingError(f"order is {row['status']}", status_code=409)
            event_id = f"manual:{order_id}:{txn}"
            existing_event = connection.execute(
                "SELECT 1 FROM payment_events WHERE provider_event_id = ?", (event_id,)
            ).fetchone()
            if existing_event is None:
                connection.execute(
                    "INSERT INTO payment_events"
                    " (id, order_id, provider, provider_event_id, event_type, amount_micros,"
                    " status, signature_valid, payload_summary, created_at)"
                    " VALUES (?, ?, 'manual', ?, 'paid', ?, 'processed', 1, ?, ?)",
                    (uuid.uuid4().hex, order_id, event_id, amount, f"manual confirm {txn}", now()),
                )
            connection.execute(
                "UPDATE payment_orders SET status = 'paid', external_txn_id = ?, paid_at = ?,"
                " updated_at = ? WHERE id = ?",
                (txn, now(), now(), order_id),
            )
        deposit = self.wallet.deposit(
            tenant_id, amount_micros=amount, ref_id=order_id,
            operator_member_id=operator_member_id, note=note or "manual order confirmation",
        )
        self.store.audit(
            tenant_id, operator_member_id, "order.confirm",
            {"order_id": order_id, "amount_micros": amount, "external_txn_id": txn},
        )
        return {"ok": True, "duplicate": False, "order": self.get_order(tenant_id, order_id), "wallet": deposit}

    def handle_callback(self, provider_name: str, headers: Mapping[str, str], body: bytes) -> dict[str, Any]:
        provider = self.providers.get_for_callback(provider_name)
        try:
            event = provider.verify_callback(headers, body)
        except PaymentSignatureError as error:
            with self.store.tx() as connection:
                connection.execute(
                    "INSERT INTO payment_events"
                    " (id, order_id, provider, provider_event_id, event_type, amount_micros,"
                    " status, signature_valid, payload_summary, created_at)"
                    " VALUES (?, NULL, ?, ?, NULL, NULL, 'rejected', 0, ?, ?)",
                    (uuid.uuid4().hex, provider_name, uuid.uuid4().hex, "invalid signature", now()),
                )
            self.store.audit(None, None, "payment.callback_rejected", {"provider": provider_name, "reason": "invalid signature"})
            raise BillingError("invalid signature", status_code=401, code="invalid_signature") from error
        except PaymentPayloadError as error:
            raise BillingError("invalid payload", status_code=400, code="invalid_payload") from error
        if event is None:
            raise BillingError("invalid payload", status_code=400, code="invalid_payload")
        with self.store.tx() as connection:
            duplicate = connection.execute(
                "SELECT * FROM payment_events WHERE provider_event_id = ?",
                (event.provider_event_id,),
            ).fetchone()
            if duplicate is not None:
                return {"ok": True, "duplicate": True}
            order = None
            if event.provider_order_id:
                order = connection.execute(
                    "SELECT * FROM payment_orders WHERE provider_order_id = ? AND method = ?",
                    (event.provider_order_id, provider_name),
                ).fetchone()
            if order is None and event.external_txn_id:
                order = connection.execute(
                    "SELECT * FROM payment_orders WHERE external_txn_id = ? AND method = ?",
                    (event.external_txn_id, provider_name),
                ).fetchone()
            if order is None:
                connection.execute(
                    "INSERT INTO payment_events"
                    " (id, order_id, provider, provider_event_id, event_type, amount_micros,"
                    " status, signature_valid, payload_summary, created_at)"
                    " VALUES (?, NULL, ?, ?, ?, ?, 'rejected', 1, ?, ?)",
                    (
                        uuid.uuid4().hex, provider_name, event.provider_event_id, event.event_type,
                        event.amount_micros, "order not found", now(),
                    ),
                )
                raise BillingError("order not found", status_code=404)
            if int(event.amount_micros) != int(order["amount_micros"]):
                connection.execute(
                    "INSERT INTO payment_events"
                    " (id, order_id, provider, provider_event_id, event_type, amount_micros,"
                    " status, signature_valid, payload_summary, created_at)"
                    " VALUES (?, ?, ?, ?, ?, ?, 'rejected', 1, ?, ?)",
                    (
                        uuid.uuid4().hex, order["id"], provider_name, event.provider_event_id,
                        event.event_type, event.amount_micros, "amount mismatch", now(),
                    ),
                )
                raise BillingError("amount does not match order", status_code=400, code="amount_mismatch")
            if event.event_type == "failed":
                connection.execute(
                    "INSERT INTO payment_events"
                    " (id, order_id, provider, provider_event_id, event_type, amount_micros,"
                    " status, signature_valid, payload_summary, created_at)"
                    " VALUES (?, ?, ?, ?, 'failed', ?, 'processed', 1, ?, ?)",
                    (uuid.uuid4().hex, order["id"], provider_name, event.provider_event_id,
                     event.amount_micros, "payment failed", now()),
                )
                if order["status"] == "pending":
                    connection.execute(
                        "UPDATE payment_orders SET status = 'failed', updated_at = ? WHERE id = ?",
                        (now(), order["id"]),
                    )
                return {"ok": True, "status": "failed"}
            if order["status"] == "paid":
                connection.execute(
                    "INSERT INTO payment_events"
                    " (id, order_id, provider, provider_event_id, event_type, amount_micros,"
                    " status, signature_valid, payload_summary, created_at)"
                    " VALUES (?, ?, ?, ?, 'paid', ?, 'duplicate', 1, ?, ?)",
                    (uuid.uuid4().hex, order["id"], provider_name, event.provider_event_id,
                     event.amount_micros, "already paid", now()),
                )
                return {"ok": True, "duplicate": True}
            if order["status"] == "expired":
                connection.execute(
                    "INSERT INTO payment_events"
                    " (id, order_id, provider, provider_event_id, event_type, amount_micros,"
                    " status, signature_valid, payload_summary, created_at)"
                    " VALUES (?, ?, ?, ?, 'paid', ?, 'late_paid', 1, ?, ?)",
                    (uuid.uuid4().hex, order["id"], provider_name, event.provider_event_id,
                     event.amount_micros, "order expired; late paid", now()),
                )
                connection.execute(
                    "INSERT INTO alert_events"
                    " (id, tenant_id, rule_kind, threshold_micros, current_micros, channel, status, created_at)"
                    " VALUES (?, ?, 'late_payment', ?, ?, 'inbox', 'recorded', ?)",
                    (uuid.uuid4().hex, order["tenant_id"], order["amount_micros"],
                     event.amount_micros, now()),
                )
                return {"ok": True, "status": "late_paid"}
            connection.execute(
                "INSERT INTO payment_events"
                " (id, order_id, provider, provider_event_id, event_type, amount_micros,"
                " status, signature_valid, payload_summary, created_at)"
                " VALUES (?, ?, ?, ?, 'paid', ?, 'processed', 1, ?, ?)",
                (uuid.uuid4().hex, order["id"], provider_name, event.provider_event_id,
                 event.amount_micros, "paid callback", now()),
            )
            connection.execute(
                "UPDATE payment_orders SET status = 'paid', external_txn_id = ?, paid_at = ?,"
                " updated_at = ? WHERE id = ?",
                (event.external_txn_id or event.provider_order_id, now(), now(), order["id"]),
            )
        self.wallet.deposit(
            order["tenant_id"], amount_micros=int(order["amount_micros"]),
            ref_id=order["id"], note=f"payment callback {provider_name}",
        )
        return {"ok": True, "duplicate": False}

    # ---- refunds -------------------------------------------------------
    def refund_order(
        self,
        tenant_id: str,
        order_id: str,
        *,
        amount_micros: int,
        reason: str = "",
        operator_member_id: str | None = None,
    ) -> dict[str, Any]:
        amount = int(amount_micros)
        if amount <= 0:
            raise BillingError("amount_micros must be positive", status_code=400)
        with self.store.tx() as connection:
            self._expire_due(connection, tenant_id)
            order = connection.execute(
                "SELECT * FROM payment_orders WHERE id = ? AND tenant_id = ?",
                (order_id, tenant_id),
            ).fetchone()
            if order is None:
                raise BillingError("order not found", status_code=404)
            if order["status"] not in {"paid", "partially_refunded"}:
                raise BillingError(f"order is {order['status']}", status_code=409)
            refunded = int(
                connection.execute(
                    "SELECT COALESCE(SUM(amount_micros),0) FROM refunds"
                    " WHERE order_id = ? AND status = 'completed'",
                    (order_id,),
                ).fetchone()[0]
            )
            if refunded + amount > int(order["amount_micros"]):
                raise BillingError("refund exceeds order amount", status_code=400, code="refund_exceeds_order")
            refund_id = uuid.uuid4().hex
            connection.execute(
                "INSERT INTO refunds"
                " (id, tenant_id, order_id, amount_micros, reason, status, operator_member_id, created_at)"
                " VALUES (?, ?, ?, ?, ?, 'completed', ?, ?)",
                (refund_id, tenant_id, order_id, amount, (reason or "")[:200] or None, operator_member_id, now()),
            )
            total_refunded = refunded + amount
            new_status = "refunded" if total_refunded >= int(order["amount_micros"]) else "partially_refunded"
            connection.execute(
                "UPDATE payment_orders SET status = ?, updated_at = ? WHERE id = ?",
                (new_status, now(), order_id),
            )
            refund_row = connection.execute("SELECT * FROM refunds WHERE id = ?", (refund_id,)).fetchone()
        wallet_result = self.wallet.refund_to_wallet(
            tenant_id, amount_micros=amount, refund_id=refund_id, operator_member_id=operator_member_id
        )
        self.store.audit(
            tenant_id, operator_member_id, "order.refund",
            {"order_id": order_id, "refund_id": refund_id, "amount_micros": amount, "reason": (reason or "")[:200]},
        )
        return {"ok": True, "refund": dict(refund_row), "wallet": wallet_result}

    def list_refunds(self, tenant_id: str, *, order_id: str | None = None) -> list[dict[str, Any]]:
        clauses = ["tenant_id = ?"]
        values: list[Any] = [tenant_id]
        if order_id:
            clauses.append("order_id = ?")
            values.append(order_id)
        with self.store._connect() as connection:
            rows = connection.execute(
                f"SELECT * FROM refunds WHERE {' AND '.join(clauses)} ORDER BY created_at DESC",
                values,
            ).fetchall()
        return [dict(row) for row in rows]

    # ---- reconciliation ------------------------------------------------
    def export_reconciliation(self, tenant_id: str, *, period_start: str, period_end: str) -> tuple[str, str]:
        with self.store._connect() as connection:
            orders = connection.execute(
                "SELECT id, amount_micros, currency, status, external_txn_id, created_at"
                " FROM payment_orders WHERE tenant_id = ? AND created_at >= ? AND created_at < ?"
                " ORDER BY created_at",
                (tenant_id, period_start, period_end),
            ).fetchall()
            refunds = connection.execute(
                "SELECT id, order_id, amount_micros, status, created_at FROM refunds"
                " WHERE tenant_id = ? AND created_at >= ? AND created_at < ? ORDER BY created_at",
                (tenant_id, period_start, period_end),
            ).fetchall()
            ledger = connection.execute(
                "SELECT id, entry_type, amount_micros, currency, ref_type, ref_id, created_at"
                " FROM wallet_ledger WHERE tenant_id = ? AND created_at >= ? AND created_at < ?"
                " ORDER BY created_at",
                (tenant_id, period_start, period_end),
            ).fetchall()
            wallet = connection.execute(
                "SELECT balance_micros, frozen_micros, debt_micros FROM wallets WHERE tenant_id = ?",
                (tenant_id,),
            ).fetchone()
        buffer = io.StringIO()
        writer = csv.writer(buffer)
        writer.writerow(["section", "id", "reference", "amount_micros", "currency", "status_or_type", "created_at"])
        for row in orders:
            writer.writerow(["order", row["id"], row["external_txn_id"] or "", row["amount_micros"],
                             row["currency"], row["status"], row["created_at"]])
        for row in refunds:
            writer.writerow(["refund", row["id"], row["order_id"], row["amount_micros"], "",
                             row["status"], row["created_at"]])
        for row in ledger:
            writer.writerow(["ledger", row["id"], row["ref_id"] or "", row["amount_micros"],
                             row["currency"], row["entry_type"], row["created_at"]])
        if wallet is not None:
            writer.writerow(["wallet_summary", tenant_id, "", wallet["balance_micros"],
                             "", f"frozen={wallet['frozen_micros']};debt={wallet['debt_micros']}", now()])
        return "\ufeff" + buffer.getvalue(), "text/csv; charset=utf-8"

    def reconcile(
        self,
        tenant_id: str,
        *,
        channel: str,
        rows: list[dict[str, Any]],
        period_start: str,
        period_end: str,
        actor_member_id: str | None = None,
    ) -> dict[str, Any]:
        with self.store.tx() as connection:
            self._expire_due(connection, tenant_id)
        with self.store._connect() as connection:
            paid_orders = connection.execute(
                "SELECT id, amount_micros, external_txn_id, provider_order_id, currency, status"
                " FROM payment_orders WHERE tenant_id = ? AND status IN ('paid','partially_refunded','refunded')"
                " AND created_at >= ? AND created_at < ?",
                (tenant_id, period_start, period_end),
            ).fetchall()
        platform_by_id: dict[str, dict[str, Any]] = {}
        for row in paid_orders:
            for identifier in (row["external_txn_id"], row["id"], row["provider_order_id"]):
                if identifier:
                    platform_by_id[str(identifier)] = dict(row)
        channel_by_id: dict[str, dict[str, Any]] = {}
        differences: list[dict[str, Any]] = []
        for row in rows:
            txn = str(row.get("transaction_id") or row.get("external_txn_id") or row.get("id") or "")
            if not txn:
                continue
            channel_by_id[txn] = row
            match = platform_by_id.get(txn)
            if match is None:
                differences.append({"type": "missing_in_platform", "transaction_id": txn, "amount_micros": row.get("amount_micros")})
                continue
            if row.get("amount_micros") is not None and int(row["amount_micros"]) != int(match["amount_micros"]):
                differences.append(
                    {
                        "type": "amount_mismatch", "transaction_id": txn,
                        "channel_micros": int(row["amount_micros"]), "platform_micros": int(match["amount_micros"]),
                    }
                )
        for txn, match in platform_by_id.items():
            if txn not in channel_by_id and match["external_txn_id"] == txn:
                differences.append(
                    {"type": "missing_in_channel", "transaction_id": txn, "amount_micros": match["amount_micros"]}
                )
        record_id = uuid.uuid4().hex
        channel_summary = {"count": len(rows), "total_micros": sum(int(r.get("amount_micros") or 0) for r in rows)}
        platform_summary = {
            "count": len(paid_orders),
            "total_micros": sum(int(row["amount_micros"]) for row in paid_orders),
        }
        with self.store.tx() as connection:
            connection.execute(
                "INSERT INTO billing_reconciliations"
                " (id, tenant_id, period_start, period_end, channel_summary_json, platform_summary_json,"
                " differences_json, generated_by, created_at)"
                " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    record_id, tenant_id, period_start, period_end,
                    json.dumps(channel_summary), json.dumps(platform_summary),
                    json.dumps(differences, ensure_ascii=False), actor_member_id, now(),
                ),
            )
        self.store.audit(tenant_id, actor_member_id, "reconciliation.create",
                         {"channel": channel, "differences": len(differences)})
        return {
            "ok": True, "id": record_id, "channel": channel,
            "channel_summary": channel_summary, "platform_summary": platform_summary,
            "differences": differences,
        }
