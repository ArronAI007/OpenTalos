"""Sales pricing, markup derivation and price snapshots (017 US2/US3)."""

from __future__ import annotations

import datetime
import uuid
from typing import Any

from billing_platform.auth import BillingError
from billing_platform.money import MICROS
from billing_platform.store import BillingStore, now

_PRICE_FIELDS = (
    "input_per_mtok_micros",
    "output_per_mtok_micros",
    "cached_per_mtok_micros",
    "reasoning_per_mtok_micros",
)


def _normalize_time(value: str | None) -> str:
    if not value:
        return now()
    try:
        parsed = datetime.datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as error:
        raise BillingError("effective_from must be an ISO timestamp", status_code=400) from error
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=datetime.timezone.utc)
    return parsed.astimezone(datetime.timezone.utc).replace(microsecond=0).isoformat()


class PricingService:
    def __init__(self, store: BillingStore, control_store=None) -> None:
        self.store = store
        self.control_store = control_store

    def list_prices(self, model_id: str | None = None) -> list[dict[str, Any]]:
        with self.store._connect() as connection:
            if model_id:
                rows = connection.execute(
                    "SELECT * FROM model_sale_prices WHERE model_id = ? ORDER BY effective_from DESC",
                    (model_id,),
                ).fetchall()
            else:
                rows = connection.execute(
                    "SELECT * FROM model_sale_prices ORDER BY model_id, effective_from DESC"
                ).fetchall()
        return [self._row(row) for row in rows]

    def _row(self, row) -> dict[str, Any]:
        payload = dict(row)
        payload["explicit_free"] = bool(payload["explicit_free"])
        return payload

    def _latest(self, model_id: str, at: str) -> dict[str, Any] | None:
        with self.store._connect() as connection:
            row = connection.execute(
                "SELECT * FROM model_sale_prices WHERE model_id = ? AND effective_from <= ?"
                " ORDER BY effective_from DESC, rowid DESC LIMIT 1",
                (model_id, at),
            ).fetchone()
        return None if row is None else self._row(row)

    def _derive_from_cost(self, model_id: str, markup_bp: int) -> dict[str, int] | None:
        if self.control_store is None:
            return None
        cost = self.control_store.get_model_price(model_id)
        if cost is None:
            return None

        def derive(value: Any) -> int:
            if value is None:
                return 0
            base = float(value) * MICROS
            return max(0, int(round(base * (10000 + int(markup_bp)) / 10000)))

        return {
            "input_per_mtok_micros": derive(cost.get("input_per_mtok")),
            "output_per_mtok_micros": derive(cost.get("output_per_mtok")),
            "cached_per_mtok_micros": derive(
                cost.get("cached_per_mtok") if cost.get("cached_per_mtok") is not None else cost.get("input_per_mtok")
            ),
            "reasoning_per_mtok_micros": derive(
                cost.get("reasoning_per_mtok") if cost.get("reasoning_per_mtok") is not None else cost.get("output_per_mtok")
            ),
        }

    def resolve(self, model_id: str, *, at: str | None = None) -> dict[str, Any]:
        """Resolve the effective price snapshot; returns {priced: False} when unpriced."""
        stamp = _normalize_time(at) if at else now()
        config = self.store.config()
        row = self._latest(model_id, stamp)
        if row is not None:
            prices = {field: int(row.get(field) or 0) for field in _PRICE_FIELDS}
            if row.get("explicit_free"):
                return {
                    "priced": True,
                    "source": "free",
                    "explicit_free": True,
                    "prices": {field: 0 for field in _PRICE_FIELDS},
                    "markup_basis_points": None,
                    "effective_from": row["effective_from"],
                    "captured_at": stamp,
                }
            if any(value > 0 for value in prices.values()):
                return {
                    "priced": True,
                    "source": "fixed",
                    "explicit_free": False,
                    "prices": prices,
                    "markup_basis_points": row.get("markup_basis_points"),
                    "effective_from": row["effective_from"],
                    "captured_at": stamp,
                }
            if row.get("markup_basis_points") is not None:
                derived = self._derive_from_cost(model_id, int(row["markup_basis_points"]))
                if derived is not None:
                    return {
                        "priced": True,
                        "source": "markup",
                        "explicit_free": False,
                        "prices": derived,
                        "markup_basis_points": int(row["markup_basis_points"]),
                        "effective_from": row["effective_from"],
                        "captured_at": stamp,
                    }
        default_markup = int(config.get("default_markup_basis_points") or 0)
        if default_markup > 0:
            derived = self._derive_from_cost(model_id, default_markup)
            if derived is not None:
                return {
                    "priced": True,
                    "source": "default_markup",
                    "explicit_free": False,
                    "prices": derived,
                    "markup_basis_points": default_markup,
                    "effective_from": stamp,
                    "captured_at": stamp,
                }
        return {"priced": False, "source": "unpriced", "prices": {}, "captured_at": stamp}

    def require_snapshot(self, model_id: str) -> dict[str, Any]:
        snapshot = self.resolve(model_id)
        if not snapshot.get("priced"):
            raise BillingError("model is not priced", status_code=400, code="pricing_missing")
        return snapshot

    def set_price(
        self,
        model_id: str,
        *,
        input_per_mtok_micros: int = 0,
        output_per_mtok_micros: int = 0,
        cached_per_mtok_micros: int = 0,
        reasoning_per_mtok_micros: int = 0,
        markup_basis_points: int | None = None,
        explicit_free: bool = False,
        effective_from: str | None = None,
        actor_member_id: str | None = None,
    ) -> dict[str, Any]:
        clean = (model_id or "").strip()
        if not clean or len(clean) > 200:
            raise BillingError("model_id is required", status_code=400)
        values = {
            "input_per_mtok_micros": int(input_per_mtok_micros or 0),
            "output_per_mtok_micros": int(output_per_mtok_micros or 0),
            "cached_per_mtok_micros": int(cached_per_mtok_micros or 0),
            "reasoning_per_mtok_micros": int(reasoning_per_mtok_micros or 0),
        }
        if any(value < 0 for value in values.values()):
            raise BillingError("prices must be non-negative", status_code=400)
        if markup_basis_points is not None and int(markup_basis_points) < 0:
            raise BillingError("markup_basis_points must be non-negative", status_code=400)
        if explicit_free and any(value > 0 for value in values.values()):
            raise BillingError("explicit_free requires all unit prices to be zero", status_code=400)
        if not explicit_free and not any(value > 0 for value in values.values()) and markup_basis_points is None:
            raise BillingError("provide at least one unit price, markup, or explicit_free", status_code=400)
        stamp = _normalize_time(effective_from)
        price_id = uuid.uuid4().hex
        with self.store.tx() as connection:
            connection.execute(
                "INSERT INTO model_sale_prices"
                " (id, model_id, input_per_mtok_micros, output_per_mtok_micros,"
                " cached_per_mtok_micros, reasoning_per_mtok_micros, markup_basis_points,"
                " explicit_free, effective_from, created_by_member_id, updated_at)"
                " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    price_id, clean,
                    values["input_per_mtok_micros"], values["output_per_mtok_micros"],
                    values["cached_per_mtok_micros"], values["reasoning_per_mtok_micros"],
                    None if markup_basis_points is None else int(markup_basis_points),
                    int(explicit_free), stamp, actor_member_id, now(),
                ),
            )
        self.store.audit(
            None, actor_member_id, "pricing.set",
            {"model_id": clean, **values, "markup_basis_points": markup_basis_points, "explicit_free": explicit_free},
        )
        with self.store._connect() as connection:
            row = connection.execute("SELECT * FROM model_sale_prices WHERE id = ?", (price_id,)).fetchone()
        return self._row(row)
