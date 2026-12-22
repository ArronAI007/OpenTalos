"""Billing service wiring defaults (017 T009)."""

from __future__ import annotations

import pytest

from billing_platform.service import BillingService
from model_platform.control_plane import ControlPlaneStore


def test_billing_service_defaults_and_idempotent_init(tmp_path) -> None:
    db = tmp_path / "chat.db"
    billing = BillingService(db, control_store=ControlPlaneStore(db))
    assert billing.default_tenant_id() == billing.store.default_tenant()["id"]
    principal = billing.auth.local_principal()
    assert principal["local"] is True and principal["tenant_id"] == billing.default_tenant_id()
    enriched = billing.enrich_principal({"id": "local", "local": True})
    assert enriched["tenant_id"] == billing.default_tenant_id()
    # schedule check is safe on empty data
    assert billing.check_schedule()["period_id"]
