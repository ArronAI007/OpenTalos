"""Pluggable payment provider contract (017 US5 T043)."""

from __future__ import annotations

import json

import pytest

from billing_platform.auth import BillingError
from billing_platform.payments import (
    ManualProvider, PaymentPayloadError, PaymentSignatureError, ProviderRegistry,
)


def test_fake_provider_signature_and_payload_validation(fake_provider) -> None:
    body = json.dumps({
        "event_id": "evt-1", "event_type": "paid", "amount_micros": 1000,
        "provider_order_id": "fake-1",
    }).encode()
    headers = {"x-fake-signature": fake_provider.sign(body)}
    event = fake_provider.verify_callback(headers, body)
    assert event.provider_event_id == "evt-1" and event.amount_micros == 1000
    with pytest.raises(PaymentSignatureError):
        fake_provider.verify_callback({"x-fake-signature": "bad"}, body)
    bad_body = b"not-json"
    with pytest.raises(PaymentPayloadError):
        fake_provider.verify_callback({"x-fake-signature": fake_provider.sign(bad_body)}, bad_body)
    unsigned = json.dumps({"event_type": "paid"}).encode()
    with pytest.raises(PaymentPayloadError):
        fake_provider.verify_callback({"x-fake-signature": fake_provider.sign(unsigned)}, unsigned)


def test_registry_manual_and_unknown(providers, fake_provider) -> None:
    assert isinstance(providers.get("manual"), ManualProvider)
    assert providers.get("fake") is fake_provider
    with pytest.raises(BillingError) as unknown:
        providers.get("alipay")
    assert unknown.value.status_code == 400 and unknown.value.code == "unknown_payment_method"
    with pytest.raises(BillingError) as unknown_cb:
        providers.get_for_callback("alipay")
    assert unknown_cb.value.status_code == 404
    manual = providers.get("manual")
    with pytest.raises(PaymentPayloadError):
        manual.verify_callback({}, b"{}")
