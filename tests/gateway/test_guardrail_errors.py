"""Guardrail gateway failure classes (020 T005)."""

from __future__ import annotations

from gateway.errors import FAILURE_CLASSES, GatewayError, classify_failure, is_retryable


def test_guardrail_error_classes() -> None:
    for name, status in (("guardrail_blocked", 451), ("guardrail_unavailable", 503)):
        assert name in FAILURE_CLASSES
        error = GatewayError(name, "guardrail detail", extra={"guardrail": {"stage": "request", "category": "hate"}})
        assert error.status_code == status
        assert error.extra["guardrail"]["category"] == "hate"
        assert classify_failure(error) == name
        assert is_retryable(error) is False
