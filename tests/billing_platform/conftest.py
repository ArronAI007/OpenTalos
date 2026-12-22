"""Fixtures for billing platform tests (017 T002)."""

from __future__ import annotations

import hashlib
import hmac
import json
from pathlib import Path

import pytest

from billing_platform.auth import AuthService
from billing_platform.payments import PaymentProvider, PaymentSignatureError, PaymentPayloadError, ProviderEvent, ProviderRegistry
from billing_platform.service import BillingService
from billing_platform.store import BillingStore
from model_platform.control_plane import ControlPlaneStore


@pytest.fixture
def db_path(tmp_path: Path) -> Path:
    return tmp_path / "chat.db"


@pytest.fixture
def store(db_path: Path) -> BillingStore:
    return BillingStore(db_path)


@pytest.fixture
def control_store(db_path: Path) -> ControlPlaneStore:
    return ControlPlaneStore(db_path)


@pytest.fixture
def service(db_path: Path, control_store: ControlPlaneStore) -> BillingService:
    return BillingService(db_path, control_store=control_store)


def make_tenant(service: BillingService, name: str = "Acme", *, owner: str | None = None, password: str = "secret1"):
    username = owner or f"{name.lower()}-owner"
    tenant = service.auth.create_tenant(name=name, owner_username=username, owner_password=password)
    token = service.auth.login(username, password)["token"]
    return tenant, service.auth.authenticate_token(token)


class FakePaymentProvider:
    """HMAC-SHA256 test provider implementing the 017 provider contract."""

    name = "fake"

    def __init__(self, secret: bytes = b"test-secret") -> None:
        self.secret = secret
        self.created = []
        self.refunded = []

    def create_order(self, order: dict) -> dict:
        provider_order_id = f"fake-{order['id'][:8]}"
        self.created.append(provider_order_id)
        return {"provider_order_id": provider_order_id, "redirect_url": "https://pay.example.test/checkout"}

    def sign(self, body: bytes) -> str:
        return hmac.new(self.secret, body, hashlib.sha256).hexdigest()

    def verify_callback(self, headers, body: bytes) -> ProviderEvent:
        signature = headers.get("x-fake-signature") or headers.get("X-Fake-Signature")
        expected = self.sign(body)
        if not signature or not hmac.compare_digest(signature, expected):
            raise PaymentSignatureError("bad signature")
        try:
            payload = json.loads(body.decode("utf-8"))
        except Exception as error:  # noqa: BLE001
            raise PaymentPayloadError("bad json") from error
        if not payload.get("event_id") or not payload.get("provider_order_id"):
            raise PaymentPayloadError("missing fields")
        return ProviderEvent(
            provider_event_id=str(payload["event_id"]),
            event_type=str(payload.get("event_type", "paid")),
            amount_micros=int(payload.get("amount_micros") or 0),
            currency=str(payload.get("currency", "USD")),
            provider_order_id=str(payload["provider_order_id"]),
            external_txn_id=payload.get("external_txn_id"),
            payload_summary="fake callback",
        )

    def refund(self, order, amount_micros):
        self.refunded.append((order["id"], amount_micros))
        return {"status": "refunded"}


@pytest.fixture
def fake_provider() -> FakePaymentProvider:
    return FakePaymentProvider()


@pytest.fixture
def providers(fake_provider) -> ProviderRegistry:
    registry = ProviderRegistry()
    registry.register(fake_provider)
    return registry
