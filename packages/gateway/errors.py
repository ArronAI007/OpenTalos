"""Structured gateway failures, request context and credential scrubbing (016)."""

from __future__ import annotations

import asyncio
import re
from typing import Any

import httpx

from gateway.upstream import GatewayUpstreamError

FAILURE_CLASSES = (
    "client_cancelled",
    "upstream_timeout",
    "upstream_malformed",
    "invalid_request",
    "upstream_rejected",
    "no_eligible_candidate",
    "all_candidates_failed",
    # 017 billing failure classes
    "pricing_missing",
    "insufficient_balance",
    "tenant_suspended",
    "budget_exhausted",
    # 019 governance failure classes
    "model_not_entitled",
    "plan_quota_exceeded",
    "rate_limit_exceeded",
    "concurrency_limit_exceeded",
    # 020 guardrail failure classes
    "guardrail_blocked",
    "guardrail_unavailable",
)

_STATUS_BY_CLASS = {
    "invalid_request": 400,
    "no_eligible_candidate": 400,
    "pricing_missing": 400,
    "insufficient_balance": 402,
    "tenant_suspended": 403,
    "budget_exhausted": 429,
    "model_not_entitled": 403,
    "plan_quota_exceeded": 429,
    "rate_limit_exceeded": 429,
    "concurrency_limit_exceeded": 429,
    "guardrail_blocked": 451,
    "guardrail_unavailable": 503,
    "upstream_timeout": 504,
    "upstream_malformed": 502,
    "all_candidates_failed": 502,
}

_CREDENTIAL_URL = re.compile(r"://[^/@\s]+@")
_CREDENTIAL_KV = re.compile(
    r"(?i)(password|passphrase|token|secret|authorization)\s*[=:]\s*\S+"
)


def scrub_error_text(text: Any) -> str:
    """Strip credential-looking fragments from error text (FR-005)."""
    cleaned = _CREDENTIAL_URL.sub("://***@", str(text or ""))
    return _CREDENTIAL_KV.sub(r"\1=***", cleaned)


class GatewayError(GatewayUpstreamError):
    """A classified gateway failure returned to clients and stored in logs."""

    def __init__(
        self,
        failure_class: str,
        detail: str,
        *,
        status_code: int | None = None,
        attempts: list[dict[str, Any]] | None = None,
        request_id: str | None = None,
        headers: dict[str, str] | None = None,
        extra: dict[str, Any] | None = None,
    ) -> None:
        if failure_class not in FAILURE_CLASSES:
            raise ValueError(f"unknown failure class: {failure_class}")
        safe_detail = scrub_error_text(detail)
        resolved_status = status_code or _STATUS_BY_CLASS.get(failure_class, 502)
        super().__init__(resolved_status, safe_detail, failure_class=failure_class)
        self.attempts = attempts
        self.request_id = request_id
        self.headers = dict(headers or {})
        self.extra = dict(extra or {})

    def __str__(self) -> str:
        return self.detail


def classify_failure(error: BaseException) -> str:
    """Map any internal exception to one of the canonical failure classes."""
    if isinstance(error, GatewayError):
        return error.failure_class
    if isinstance(error, asyncio.CancelledError):
        return "client_cancelled"
    failure_class = getattr(error, "failure_class", None)
    if isinstance(failure_class, str) and failure_class in FAILURE_CLASSES:
        return failure_class
    if isinstance(error, httpx.TimeoutException):
        return "upstream_timeout"
    status = getattr(error, "status_code", None)
    if status is not None:
        if status in (401, 403, 404, 400, 422):
            return "upstream_rejected"
        if status == 504:
            return "upstream_timeout"
        if status >= 500 or status in (408, 409, 425, 429):
            return "all_candidates_failed"
    if isinstance(error, ValueError):
        return "invalid_request"
    return "all_candidates_failed"


def is_retryable(error: BaseException) -> bool:
    """Only timeouts, network errors, 408/409/425/429 and 5xx are retryable."""
    failure_class = classify_failure(error)
    if failure_class in {"client_cancelled", "invalid_request", "no_eligible_candidate",
                         "upstream_rejected", "model_not_entitled", "plan_quota_exceeded",
                         "rate_limit_exceeded", "concurrency_limit_exceeded", "guardrail_blocked",
                         "guardrail_unavailable"}:
        return False
    status = getattr(error, "status_code", None)
    if status is not None:
        return status in {408, 409, 425, 429} or status >= 500
    return True
