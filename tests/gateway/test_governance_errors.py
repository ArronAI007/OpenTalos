"""Governance/gateway structured error extensions (019 T007)."""

from __future__ import annotations

from gateway.errors import (
    FAILURE_CLASSES,
    GatewayError,
    classify_failure,
    is_retryable,
)
from governance_platform.errors import GovernanceError


def test_governance_error_fields_and_gateway_extension() -> None:
    error = GovernanceError(
        "rate_limit_exceeded", "tenant rate limit exceeded", status_code=429,
        limit_type="rpm", retry_after=12, headers={"Retry-After": "12", "X-RateLimit-Limit": "60"},
        extra={"limit_type": "rpm", "retry_after": 12},
    )
    assert error.code == "rate_limit_exceeded" and error.status_code == 429
    assert error.retry_after == 12 and error.headers["Retry-After"] == "12"
    for name, status in (
        ("model_not_entitled", 403), ("plan_quota_exceeded", 429),
        ("rate_limit_exceeded", 429), ("concurrency_limit_exceeded", 429),
    ):
        assert name in FAILURE_CLASSES
        gateway_error = GatewayError(name, "detail", headers={"Retry-After": "1"}, extra={"limit_type": "rpm"})
        assert gateway_error.status_code == status
        assert gateway_error.headers["Retry-After"] == "1"
        assert gateway_error.extra["limit_type"] == "rpm"
        assert classify_failure(gateway_error) == name
        assert is_retryable(gateway_error) is False
