"""Governance domain errors shared by API and gateway (019)."""

from __future__ import annotations

from typing import Any


class GovernanceError(RuntimeError):
    def __init__(
        self,
        code: str,
        detail: str,
        *,
        status_code: int = 400,
        limit_type: str | None = None,
        retry_after: int | None = None,
        reset_at: str | None = None,
        headers: dict[str, str] | None = None,
        extra: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(detail)
        self.code = code
        self.detail = detail
        self.status_code = int(status_code)
        self.limit_type = limit_type
        self.retry_after = int(retry_after) if retry_after is not None else None
        self.reset_at = reset_at
        self.headers = dict(headers or {})
        self.extra = dict(extra or {})
