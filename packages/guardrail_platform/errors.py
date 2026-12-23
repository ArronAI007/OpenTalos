"""Guardrail domain errors (020)."""

from __future__ import annotations

from typing import Any


class GuardrailError(RuntimeError):
    def __init__(
        self, code: str, detail: str, *, status_code: int = 400,
        guardrail: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(detail)
        self.code = code
        self.detail = detail
        self.status_code = int(status_code)
        self.guardrail = dict(guardrail or {})
