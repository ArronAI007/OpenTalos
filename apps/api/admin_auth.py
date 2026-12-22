"""Unified admin authentication: sessions, admin.* gateway keys and local fallback (018)."""

from __future__ import annotations

import os
from typing import Any

from billing_platform.auth import BillingError, has_permission
from fastapi import HTTPException, Request
from gateway_access.store import GatewayAccessDeniedError

_PROXY_HEADERS = {"x-forwarded-for", "x-forwarded-host", "forwarded", "x-real-ip"}
_LOCAL_HOSTS = {"127.0.0.1", "::1", "localhost", "testclient"}

SCOPE_TO_PERMISSIONS = {
    "admin.keys": {"admin.keys", "gateway_keys.own", "gateway_keys.manage"},
    "admin.issuers": {"admin.issuers", "identity.manage"},
    "admin.oidc": {"admin.oidc", "identity.manage"},
    "admin.audit": {"admin.audit"},
    "admin.tenant": {"admin.tenant", "platform.manage"},
}


def _key_principal(key: dict[str, Any]) -> dict[str, Any]:
    permissions: set[str] = set()
    for scope in key.get("scopes") or []:
        permissions.update(SCOPE_TO_PERMISSIONS.get(scope, set()))
    return {
        "kind": "admin_key", "key_id": key["id"], "tenant_id": key.get("tenant_id"),
        "member_id": None, "local": False, "role": "admin_key",
        "username": f"key:{key.get('key_prefix', '')}",
        "actor_type": "admin_key", "actor_label": f"key:{(key.get('key_prefix') or '')[:12]}",
        "scopes": list(key.get("scopes") or []),
        "permissions": sorted(permissions), "access_key": key,
    }


def resolve_admin_principal(
    billing, access_store, request: Request, *, force_recheck: bool = True
) -> dict[str, Any]:
    """Authenticate a session token/cookie OR an admin.* gateway key OR local fallback."""
    auth_header = request.headers.get("authorization") or ""
    token = None
    if auth_header.startswith("Bearer "):
        token = auth_header.removeprefix("Bearer ").strip() or None
    if token is None:
        token = request.cookies.get("opentalos_billing_session")
    if token and access_store is not None and token.startswith("ok_issuer_"):
        raise HTTPException(401, "issuer key cannot access management API")
    if token:
        session_error: BillingError | None = None
        try:
            principal = billing.auth.authenticate_token(token, force_recheck=force_recheck)
            principal.update({
                "kind": "session", "actor_type": "local" if principal.get("local") else "member",
                "actor_label": principal.get("username") or "member",
                "permissions": sorted(principal.get("permissions") or []),
            })
            return principal
        except BillingError as error:
            session_error = error
        if access_store is not None:
            try:
                key = access_store.authenticate(f"Bearer {token}")
            except GatewayAccessDeniedError:
                key = None
            if key is not None and key.get("kind") != "issuer":
                principal = _key_principal(key)
                if principal["tenant_id"]:
                    return principal
        status = session_error.status_code if session_error else 401
        detail = session_error.detail if session_error else "authentication required"
        raise HTTPException(status, detail)
    # local fallback
    host = request.client.host if request.client else ""
    proxy_forwarded = bool(_PROXY_HEADERS & {key.lower() for key in request.headers})
    platform_ok = True
    try:
        with billing.store._connect() as connection:
            tables = {
                r["name"] for r in connection.execute("SELECT name FROM sqlite_master WHERE type='table'")
            }
            if "identity_config" in tables:
                row = connection.execute(
                    "SELECT value FROM identity_config WHERE key = 'local_admin_fallback_enabled'"
                ).fetchone()
                if row is not None:
                    import json as _json
                    platform_ok = bool(_json.loads(row["value"]))
    except Exception:  # noqa: BLE001
        platform_ok = True
    default_tenant_id = billing.default_tenant_id()
    tenant_ok = True
    try:
        with billing.store._connect() as connection:
            tables = {
                r["name"] for r in connection.execute("SELECT name FROM sqlite_master WHERE type='table'")
            }
            if "tenant_login_policies" in tables:
                row = connection.execute(
                    "SELECT allow_local_admin_fallback FROM tenant_login_policies WHERE tenant_id = ?",
                    (default_tenant_id,),
                ).fetchone()
                if row is not None:
                    tenant_ok = bool(row["allow_local_admin_fallback"])
    except Exception:  # noqa: BLE001
        tenant_ok = True
    if (
        host in _LOCAL_HOSTS
        and os.environ.get("OPENTALOS_BILLING_ALLOW_LOCAL_ADMIN", "1") != "0"
        and not proxy_forwarded
        and platform_ok
        and tenant_ok
    ):
        principal = billing.auth.local_principal()
        principal.update({
            "kind": "session", "actor_type": "local", "actor_label": "local",
            "permissions": sorted(principal.get("permissions") or []),
        })
        return principal
    raise HTTPException(401, "authentication required")


def principal_permissions(principal: dict[str, Any]) -> set[str]:
    if principal.get("permissions"):
        return set(principal["permissions"])
    role = principal.get("role") or ""
    return set(principal.get("permissions") or []) | {
        perm for perm in (
            "billing.read", "usage.read", "gateway_keys.own", "gateway_keys.manage",
            "billing.manage", "pricing.manage", "invoices.manage", "members.manage",
            "platform.manage", "recharge.create", "tenant.manage", "identity.manage",
        )
        if has_permission(role, perm)
    }


def has_admin(principal: dict[str, Any], *, permission: str | None = None,
              scopes: tuple[str, ...] = (), roles: tuple[str, ...] = ("owner", "admin")) -> bool:
    if principal.get("local"):
        return True
    if principal.get("kind") == "admin_key":
        if not scopes:
            return True
        return any(scope in (principal.get("scopes") or []) for scope in scopes)
    if permission and permission in principal_permissions(principal):
        return True
    return principal.get("role") in roles


def require_admin(principal: dict[str, Any], *, permission: str | None = "identity.manage",
                  scopes: tuple[str, ...] = (), roles: tuple[str, ...] = ("owner", "admin"),
                  billing=None) -> None:
    if has_admin(principal, permission=permission, scopes=scopes, roles=roles):
        return
    raise BillingError("forbidden", status_code=403)


def is_platform_principal(principal: dict[str, Any], billing) -> bool:
    if principal.get("local"):
        return True
    if principal.get("kind") == "admin_key":
        return (
            "admin.tenant" in (principal.get("scopes") or [])
            and principal.get("tenant_id") == billing.default_tenant_id()
        )
    return billing.auth.is_platform_admin(principal)


def client_ip(request: Request) -> str | None:
    host = request.client.host if request.client else None
    return host[:64] if host else None
