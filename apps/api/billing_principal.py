"""Shared billing request authentication for API routers (017)."""

from __future__ import annotations

import os
from typing import Any

from fastapi import HTTPException, Request

from billing_platform.auth import BillingError

_PROXY_HEADERS = {"x-forwarded-for", "x-forwarded-host", "forwarded", "x-real-ip"}
_LOCAL_HOSTS = {"127.0.0.1", "::1", "localhost", "testclient"}


def token_from_request(request: Request) -> str | None:
    auth_header = request.headers.get("authorization") or ""
    if auth_header.startswith("Bearer "):
        value = auth_header.removeprefix("Bearer ").strip()
        if value:
            return value
    cookie = request.cookies.get("opentalos_billing_session")
    return cookie or None


def resolve_principal(billing, request: Request) -> dict[str, Any]:
    """Authenticate a billing session token/cookie, or allow explicit local admin.

    Local loopback fallback can be disabled with
    OPENTALOS_BILLING_ALLOW_LOCAL_ADMIN=0 and is ignored when reverse-proxy
    headers are present.
    """
    token = token_from_request(request)
    if token:
        try:
            return billing.auth.authenticate_token(token)
        except BillingError as error:
            raise HTTPException(error.status_code, error.detail) from error
    host = request.client.host if request.client else ""
    if (
        host in _LOCAL_HOSTS
        and os.environ.get("OPENTALOS_BILLING_ALLOW_LOCAL_ADMIN", "1") != "0"
        and not (_PROXY_HEADERS & {key.lower() for key in request.headers.keys()})
    ):
        return billing.auth.local_principal()
    raise HTTPException(401, "authentication required")
