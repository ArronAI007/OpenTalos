"""Identity HTTP API: OIDC SSO, token exchange, issuers, short keys, audit (018)."""

from __future__ import annotations

import csv
import datetime
import io
import json
from typing import Any, Literal

from admin_auth import (
    client_ip,
    is_platform_principal,
    require_admin,
    resolve_admin_principal,
)
from billing_platform.auth import BillingError
from fastapi import APIRouter, HTTPException, Query, Request, Response
from fastapi.responses import JSONResponse, RedirectResponse
from identity_platform.store import now_iso
from pydantic import BaseModel, Field

COOKIE_NAME = "opentalos_billing_session"


class LoginPolicyBody(BaseModel):
    allow_local_password: bool | None = None
    allow_local_admin_fallback: bool | None = None
    enforce_sso: bool | None = None
    session_recheck_seconds: int | None = None
    session_ttl_seconds: int | None = None
    recheck_strict: bool | None = None


class OIDCConfigBody(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    issuer: str = Field(min_length=1, max_length=500)
    client_id: str = Field(min_length=1, max_length=200)
    client_secret: str | None = Field(default=None, max_length=500)
    clear_client_secret: bool = False
    token_auth_method: Literal["client_secret_basic", "client_secret_post", "none"] = "client_secret_basic"
    scopes: str = "openid profile email"
    redirect_uri: str = Field(min_length=1, max_length=500)
    jwks_uri: str | None = None
    authorization_endpoint: str | None = None
    token_endpoint: str | None = None
    userinfo_endpoint: str | None = None
    subject_claim: str = "sub"
    email_claim: str = "email"
    username_claim: str = "preferred_username"
    role_claim: str = "groups"
    role_mapping: list[dict[str, Any]] = Field(default_factory=list)
    max_auto_role: Literal["viewer", "member", "billing", "admin"] = "member"
    default_role: Literal["viewer", "member", "billing", "admin"] = "viewer"
    provisioning_mode: Literal["auto_create", "bind_only", "reject"] = "auto_create"
    enabled: bool = True


class StartBody(BaseModel):
    tenant_id: str | None = None
    return_to: str = "/billing"


class BindBody(BaseModel):
    member_id: str
    subject: str = Field(min_length=1, max_length=500)
    email: str | None = None


class IssuerCreateBody(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    max_ttl_seconds: int = Field(default=900, ge=60, le=86400)
    allowed_models: list[str] = Field(default_factory=list)
    allowed_accounts: list[str] = Field(default_factory=list)
    allowed_groups: list[str] = Field(default_factory=list)
    allowed_mcp_servers: list[str] = Field(default_factory=list)
    allowed_scopes: list[str] = Field(default_factory=lambda: ["chat.read"])
    limits: dict[str, Any] = Field(default_factory=dict)
    cascade_derived: bool = True
    note: str = ""


class IssuerUpdateBody(BaseModel):
    name: str | None = None
    max_ttl_seconds: int | None = None
    allowed_models: list[str] | None = None
    allowed_accounts: list[str] | None = None
    allowed_groups: list[str] | None = None
    allowed_mcp_servers: list[str] | None = None
    allowed_scopes: list[str] | None = None
    limits: dict[str, Any] | None = None
    cascade_derived: bool | None = None
    note: str | None = None


class KeyCreateBody(BaseModel):
    name: str | None = None
    ttl_seconds: int | None = None
    allowed_models: list[str] = Field(default_factory=list)
    allowed_accounts: list[str] = Field(default_factory=list)
    allowed_groups: list[str] = Field(default_factory=list)
    allowed_mcp_servers: list[str] = Field(default_factory=list)
    scopes: list[str] = Field(default_factory=lambda: ["chat.read"])
    limits: dict[str, Any] = Field(default_factory=dict)


class RotateBody(BaseModel):
    grace_seconds: int = Field(default=0, ge=0, le=3600)
    ttl_seconds: int | None = None


class BulkRevokeBody(BaseModel):
    issuer_id: str | None = None
    source: Literal["issuer", "oidc", "manual"] | None = None
    expires_before: str | None = None
    tenant_id: str | None = None


class TokenExchangeBody(BaseModel):
    subject_token: str | None = None
    ttl_seconds: int | None = None
    name: str | None = None
    allowed_models: list[str] | None = None
    allowed_accounts: list[str] | None = None
    allowed_groups: list[str] | None = None
    allowed_mcp_servers: list[str] | None = None
    scopes: list[str] | None = None
    limits: dict[str, Any] | None = None
    idempotency_key: str | None = None
    tenant_id: str | None = None


class IdentityConfigBody(BaseModel):
    short_key_default_ttl_seconds: int | None = None
    short_key_max_ttl_seconds: int | None = None
    oidc_session_recheck_seconds: int | None = None
    oidc_clock_skew_seconds: int | None = None
    short_key_expiry_notice_seconds: int | None = None
    local_admin_fallback_enabled: bool | None = None
    token_exchange_max_per_minute: int | None = None
    jwks_cache_ttl_seconds: int | None = None
    token_exchange_require_jti: bool | None = None
    short_key_allow_admin_scopes: bool | None = None
    short_key_expires_inflight: bool | None = None


def _parse_time(value: str | None, *, end: bool = False) -> str | None:
    if not value:
        return None
    clean = value.strip()
    if len(clean) == 10:
        try:
            day = datetime.date.fromisoformat(clean)
        except ValueError as error:
            raise HTTPException(400, "invalid date filter") from error
        if end:
            day = day + datetime.timedelta(days=1)
        return datetime.datetime(day.year, day.month, day.day, tzinfo=datetime.UTC).isoformat()
    try:
        parsed = datetime.datetime.fromisoformat(clean)
    except ValueError as error:
        raise HTTPException(400, "invalid time filter") from error
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=datetime.UTC)
    return parsed.astimezone(datetime.UTC).replace(microsecond=0).isoformat()


def create_identity_router(identity, access_store=None, billing=None) -> APIRouter:
    billing = billing or identity.billing
    access = access_store or identity.access
    router = APIRouter(prefix="/api/identity", tags=["identity"])

    def _err(error: BillingError) -> HTTPException:
        detail = f"{error.code}: {error.detail}" if error.code else error.detail
        return HTTPException(error.status_code, detail)

    def _call(fn):
        try:
            return fn()
        except BillingError as error:
            raise _err(error) from error

    def _deny_audit(tenant_id: str | None, principal: dict[str, Any] | None, reason: str,
                    request: Request, *, action: str = "admin.denied") -> None:
        try:
            identity.audit(
                tenant_id or (principal or {}).get("tenant_id"), action,
                actor_type=(principal or {}).get("actor_type", "system"),
                actor_member_id=(principal or {}).get("member_id"),
                actor_label=(principal or {}).get("actor_label"),
                result="denied", reason=reason, client_ip=client_ip(request),
            )
        except Exception:  # noqa: BLE001, S110
            pass

    def _authorize(
        request: Request, *, permission: str | None = "identity.manage",
        scopes: tuple[str, ...] = (), roles: tuple[str, ...] = ("owner", "admin"),
        force_recheck: bool = True, action: str = "admin.denied",
    ) -> dict[str, Any]:
        principal = resolve_admin_principal(billing, access, request, force_recheck=force_recheck)
        try:
            require_admin(principal, permission=permission, scopes=scopes, roles=roles, billing=billing)
        except BillingError as error:
            _deny_audit(principal.get("tenant_id"), principal, "forbidden_scope", request, action=action)
            raise _err(error) from error
        return principal

    def _tenant_scope(principal: dict[str, Any], requested: str | None, request: Request) -> str:
        own = principal.get("tenant_id") or billing.default_tenant_id()
        if requested and requested != own:
            if not is_platform_principal(principal, billing):
                _deny_audit(own, principal, "cross_tenant_denied", request)
                raise HTTPException(404, "not found")
            return requested
        return own

    def _bearer(request: Request) -> str | None:
        header = request.headers.get("authorization") or ""
        if header.lower().startswith("bearer "):
            token = header[7:].strip()
            if token:
                return token
        return None

    def _issuer_or_admin(request: Request) -> tuple[str, dict[str, Any], dict[str, Any] | None]:
        token = _bearer(request)
        if token and token.startswith("ok_issuer_"):
            try:
                key = access.authenticate(f"Bearer {token}")
            except Exception as error:
                raise HTTPException(401, "invalid or revoked issuer key") from error
            if key.get("kind") == "issuer":
                issuer = _call(lambda: identity.issuers.get_issuer(key["tenant_id"], key["id"]))
                return "issuer", key, issuer
        principal = resolve_admin_principal(billing, access, request, force_recheck=True)
        try:
            require_admin(principal, permission="identity.manage", scopes=("admin.keys", "admin.issuers"),
                          roles=("owner", "admin"), billing=billing)
        except BillingError as error:
            _deny_audit(principal.get("tenant_id"), principal, "forbidden_scope", request)
            raise _err(error) from error
        return "admin", principal, None

    def _set_session_cookie(response: Response, token: str, expires_at: str | None) -> None:
        max_age = 43200
        if expires_at:
            try:
                delta = (datetime.datetime.fromisoformat(expires_at) - datetime.datetime.now(datetime.UTC)).total_seconds()
                max_age = max(60, int(delta))
            except ValueError:
                pass
        response.set_cookie(COOKIE_NAME, token, max_age=max_age, httponly=True, samesite="strict", path="/")

    # ---- OIDC config/policy -------------------------------------------
    @router.get("/oidc/config")
    async def get_oidc_config(request: Request, tenant_id: str | None = None) -> dict[str, Any]:
        principal = _authorize(request, permission="identity.manage", scopes=("admin.oidc",), force_recheck=False)
        tenant = _tenant_scope(principal, tenant_id, request)
        return _call(lambda: identity.oidc.get_config(tenant))

    @router.put("/oidc/config")
    async def put_oidc_config(body: OIDCConfigBody, request: Request, tenant_id: str | None = None) -> dict[str, Any]:
        principal = _authorize(request, permission="identity.manage", scopes=("admin.oidc",))
        tenant = _tenant_scope(principal, tenant_id, request)
        return _call(
            lambda: identity.oidc.update_config(
                tenant, body.model_dump(), actor_type=principal.get("actor_type", "member"),
                actor_member_id=principal.get("member_id"), actor_label=principal.get("actor_label"),
                client_ip=client_ip(request),
            )
        )

    @router.get("/oidc/login-policy")
    async def get_login_policy(request: Request, tenant_id: str | None = None) -> dict[str, Any]:
        principal = _authorize(request, permission="identity.manage", scopes=("admin.oidc",), force_recheck=False)
        tenant = _tenant_scope(principal, tenant_id, request)
        return _call(lambda: identity.oidc.get_login_policy(tenant))

    @router.put("/oidc/login-policy")
    async def put_login_policy(body: LoginPolicyBody, request: Request, tenant_id: str | None = None) -> dict[str, Any]:
        principal = _authorize(request, permission="identity.manage", scopes=("admin.oidc",))
        tenant = _tenant_scope(principal, tenant_id, request)
        current = identity.oidc.get_login_policy(tenant)
        changes = body.model_dump(exclude_unset=True)
        current.update(changes)
        return _call(
            lambda: identity.oidc.update_login_policy(
                tenant, current, actor_type=principal.get("actor_type", "member"),
                actor_member_id=principal.get("member_id"), actor_label=principal.get("actor_label"),
                client_ip=client_ip(request),
            )
        )

    @router.get("/oidc/status")
    async def oidc_status(tenant_id: str | None = None) -> dict[str, Any]:
        tenant = tenant_id or billing.default_tenant_id()
        return _call(lambda: identity.oidc.public_status(tenant))

    @router.post("/oidc/start")
    async def oidc_start(body: StartBody, request: Request) -> dict[str, Any]:
        tenant = body.tenant_id or billing.default_tenant_id()
        return _call(lambda: identity.oidc.start_login(tenant, return_to=body.return_to))

    @router.get("/oidc/callback")
    async def oidc_callback(
        request: Request, code: str | None = None, state: str | None = None,
        error: str | None = None, error_description: str | None = None,
        format: str | None = None,
    ) -> Response:
        wants_json = (
            format == "json"
            or "application/json" in (request.headers.get("accept") or "")
        )
        try:
            result = identity.oidc.callback(
                code=code, state=state, error=error, error_description=error_description,
                client_ip=client_ip(request),
            )
        except BillingError as failure:
            if wants_json:
                detail = f"{failure.code}: {failure.detail}" if failure.code else failure.detail
                return JSONResponse(status_code=failure.status_code, content={"detail": detail})
            target = f"/billing?sso_error={failure.code or 'login_failed'}"
            return RedirectResponse(url=target, status_code=302)
        session = result["session"]
        if wants_json:
            response: Response = JSONResponse(content=session)
        else:
            target = result.get("return_to") or "/billing"
            separator = "&" if "?" in target else "?"
            response = RedirectResponse(url=f"{target}{separator}sso=ok", status_code=302)
        _set_session_cookie(response, session["token"], session.get("expires_at"))
        return response

    # ---- external identities ------------------------------------------
    @router.get("/identities")
    async def list_identities(request: Request, tenant_id: str | None = None) -> dict[str, Any]:
        principal = _authorize(request, permission="identity.manage", scopes=("admin.oidc",), force_recheck=False)
        tenant = _tenant_scope(principal, tenant_id, request)
        return {"identities": _call(lambda: identity.resolver.list_identities(tenant))}

    @router.post("/identities/bind", status_code=201)
    async def bind_identity(body: BindBody, request: Request, tenant_id: str | None = None) -> dict[str, Any]:
        principal = _authorize(request, permission="identity.manage", scopes=("admin.oidc",))
        tenant = _tenant_scope(principal, tenant_id, request)
        return _call(
            lambda: identity.resolver.bind(
                tenant, member_id=body.member_id, subject=body.subject, email=body.email,
                actor_member_id=principal.get("member_id"), actor_label=principal.get("actor_label"),
            )
        )

    @router.delete("/identities/{identity_id}")
    async def delete_identity(identity_id: str, request: Request, tenant_id: str | None = None) -> dict[str, Any]:
        principal = _authorize(request, permission="identity.manage", scopes=("admin.oidc",))
        tenant = _tenant_scope(principal, tenant_id, request)
        return _call(
            lambda: identity.resolver.unbind(
                tenant, identity_id, actor_member_id=principal.get("member_id"),
                actor_label=principal.get("actor_label"),
            )
        )

    # ---- issuers -------------------------------------------------------
    @router.post("/issuers", status_code=201)
    async def create_issuer(body: IssuerCreateBody, request: Request, tenant_id: str | None = None) -> dict[str, Any]:
        principal = _authorize(request, permission="identity.manage", scopes=("admin.issuers",))
        tenant = _tenant_scope(principal, tenant_id, request)
        return _call(
            lambda: identity.issuers.create_issuer(
                tenant, body.model_dump(), actor_type=principal.get("actor_type", "member"),
                actor_member_id=principal.get("member_id"), actor_label=principal.get("actor_label"),
            )
        )

    @router.get("/issuers")
    async def list_issuers(request: Request, tenant_id: str | None = None) -> dict[str, Any]:
        principal = _authorize(request, permission="identity.manage", scopes=("admin.issuers",), force_recheck=False)
        if tenant_id and is_platform_principal(principal, billing):
            return {"issuers": _call(lambda: identity.issuers.list_issuers(tenant_id))}
        tenant = _tenant_scope(principal, tenant_id, request)
        return {"issuers": _call(lambda: identity.issuers.list_issuers(tenant))}

    @router.patch("/issuers/{issuer_id}")
    async def update_issuer(issuer_id: str, body: IssuerUpdateBody, request: Request, tenant_id: str | None = None) -> dict[str, Any]:
        principal = _authorize(request, permission="identity.manage", scopes=("admin.issuers",))
        tenant = _tenant_scope(principal, tenant_id, request)
        return _call(
            lambda: identity.issuers.update_issuer(
                tenant, issuer_id, body.model_dump(exclude_unset=True),
                actor_type=principal.get("actor_type", "member"), actor_member_id=principal.get("member_id"),
                actor_label=principal.get("actor_label"),
            )
        )

    @router.delete("/issuers/{issuer_id}")
    async def revoke_issuer(
        issuer_id: str, request: Request, tenant_id: str | None = None, cascade: bool | None = None
    ) -> dict[str, Any]:
        principal = _authorize(request, permission="identity.manage", scopes=("admin.issuers",))
        tenant = _tenant_scope(principal, tenant_id, request)
        return _call(
            lambda: identity.issuers.revoke_issuer(
                tenant, issuer_id, cascade=cascade, actor_type=principal.get("actor_type", "member"),
                actor_member_id=principal.get("member_id"), actor_label=principal.get("actor_label"),
            )
        )

    # ---- short-lived keys ---------------------------------------------
    @router.post("/keys", status_code=201)
    async def create_short_key(body: KeyCreateBody, request: Request, tenant_id: str | None = None) -> dict[str, Any]:
        mode, principal, issuer_row = _issuer_or_admin(request)
        if mode == "issuer":
            assert issuer_row is not None
            tenant = issuer_row["tenant_id"]
            if tenant_id and tenant_id != tenant:
                raise HTTPException(404, "not found")
            return _call(
                lambda: identity.issuers.create_short_key(
                    tenant, body.model_dump(), issuer_id=issuer_row["id"], actor_type="issuer",
                    actor_member_id=issuer_row.get("created_by_member_id"),
                    actor_label=f"issuer:{issuer_row['name'][:40]}",
                )
            )
        tenant = _tenant_scope(principal, tenant_id, request)
        allow_admin = is_platform_principal(principal, billing)
        return _call(
            lambda: identity.issuers.create_short_key(
                tenant, body.model_dump(), issuer_id=None, actor_type=principal.get("actor_type", "member"),
                actor_member_id=principal.get("member_id"), actor_label=principal.get("actor_label"),
                allow_platform_admin_scopes=allow_admin,
            )
        )

    def _issuer_caller(request: Request) -> tuple[dict[str, Any], dict[str, Any]] | None:
        token = _bearer(request)
        if not token or not token.startswith("ok_issuer_"):
            return None
        try:
            key = access.authenticate(f"Bearer {token}")
        except Exception as error:
            raise HTTPException(401, "invalid or revoked issuer key") from error
        if key.get("kind") != "issuer":
            return None
        issuer = _call(lambda: identity.issuers.get_issuer(key["tenant_id"], key["id"]))
        return key, issuer

    @router.get("/keys")
    async def list_keys(
        request: Request, tenant_id: str | None = None, state: str | None = None,
        source: str | None = None, issuer_id: str | None = None, limit: int = Query(default=100, ge=1, le=500),
    ) -> dict[str, Any]:
        issuer_caller = _issuer_caller(request)
        if issuer_caller is not None:
            _key, issuer = issuer_caller
            if tenant_id and tenant_id != issuer["tenant_id"]:
                raise HTTPException(404, "not found")
            return {
                "keys": _call(
                    lambda: identity.issuers.list_keys(
                        issuer["tenant_id"], state=state, source=source,
                        issuer_id=issuer["id"], limit=limit,
                    )
                )
            }
        principal = _authorize(request, permission="identity.manage", scopes=("admin.keys",), force_recheck=False)
        tenant = _tenant_scope(principal, tenant_id, request)
        return {
            "keys": _call(
                lambda: identity.issuers.list_keys(
                    tenant, state=state, source=source, issuer_id=issuer_id, limit=limit
                )
            )
        }

    @router.get("/keys/expiring")
    async def expiring_keys(
        request: Request, tenant_id: str | None = None, within_seconds: int = Query(default=3600, ge=1, le=86400)
    ) -> dict[str, Any]:
        issuer_caller = _issuer_caller(request)
        if issuer_caller is not None:
            _key, issuer = issuer_caller
            if tenant_id and tenant_id != issuer["tenant_id"]:
                raise HTTPException(404, "not found")
            keys = _call(lambda: identity.issuers.expiring_keys(issuer["tenant_id"], within_seconds=within_seconds))
            return {"keys": [k for k in keys if k.get("issuer_key_id") == issuer["id"]]}
        principal = _authorize(request, permission="identity.manage", scopes=("admin.keys",), force_recheck=False)
        tenant = _tenant_scope(principal, tenant_id, request)
        return {"keys": _call(lambda: identity.issuers.expiring_keys(tenant, within_seconds=within_seconds))}

    @router.post("/keys/bulk-revoke")
    async def bulk_revoke(body: BulkRevokeBody, request: Request) -> dict[str, Any]:
        principal = _authorize(request, permission="identity.manage", scopes=("admin.keys",))
        tenant = _tenant_scope(principal, body.tenant_id, request)
        return _call(
            lambda: identity.issuers.bulk_revoke(
                tenant, issuer_id=body.issuer_id, source=body.source, expires_before=body.expires_before,
                actor_type=principal.get("actor_type", "member"), actor_member_id=principal.get("member_id"),
                actor_label=principal.get("actor_label"),
            )
        )

    @router.post("/keys/{key_id}/rotate")
    async def rotate_key(key_id: str, body: RotateBody, request: Request, tenant_id: str | None = None) -> dict[str, Any]:
        mode, principal, issuer_row = _issuer_or_admin(request)
        if mode == "issuer":
            assert issuer_row is not None
            tenant = issuer_row["tenant_id"]
            return _call(
                lambda: identity.issuers.rotate_key(
                    tenant, key_id, grace_seconds=body.grace_seconds, ttl_seconds=body.ttl_seconds,
                    actor_type="issuer", actor_label=f"issuer:{issuer_row['name'][:40]}",
                    issuer_id=issuer_row["id"],
                )
            )
        tenant = _tenant_scope(principal, tenant_id, request)
        return _call(
            lambda: identity.issuers.rotate_key(
                tenant, key_id, grace_seconds=body.grace_seconds, ttl_seconds=body.ttl_seconds,
                actor_type=principal.get("actor_type", "member"), actor_member_id=principal.get("member_id"),
                actor_label=principal.get("actor_label"),
            )
        )

    @router.delete("/keys/{key_id}")
    async def revoke_key(key_id: str, request: Request, tenant_id: str | None = None) -> dict[str, Any]:
        mode, principal, issuer_row = _issuer_or_admin(request)
        if mode == "issuer":
            assert issuer_row is not None
            return _call(
                lambda: identity.issuers.revoke_key(
                    issuer_row["tenant_id"], key_id, issuer_id=issuer_row["id"],
                    actor_type="issuer", actor_label=f"issuer:{issuer_row['name'][:40]}",
                )
            )
        tenant = _tenant_scope(principal, tenant_id, request)
        return _call(
            lambda: identity.issuers.revoke_key(
                tenant, key_id, actor_type=principal.get("actor_type", "member"),
                actor_member_id=principal.get("member_id"), actor_label=principal.get("actor_label"),
            )
        )

    # ---- token exchange ------------------------------------------------
    @router.post("/token/exchange")
    async def token_exchange(body: TokenExchangeBody, request: Request) -> dict[str, Any]:
        token = _bearer(request) or body.subject_token
        idem = body.idempotency_key or request.headers.get("idempotency-key")
        data = body.model_dump(exclude_unset=True)
        data.pop("subject_token", None)
        data.pop("idempotency_key", None)
        return _call(
            lambda: identity.exchange.exchange(
                token, data, client_ip=client_ip(request), idempotency_key=idem
            )
        )

    # ---- audit ---------------------------------------------------------
    def _audit_scope(request: Request) -> dict[str, Any]:
        return _authorize(request, permission="billing.read", scopes=("admin.audit",), force_recheck=False)

    @router.get("/audit")
    async def query_audit(
        request: Request, tenant_id: str | None = None, date_from: str | None = Query(default=None, alias="from"),
        date_to: str | None = Query(default=None, alias="to"), action: str | None = None,
        result: str | None = None, actor_type: str | None = None,
        limit: int = Query(default=100, ge=1, le=500),
    ) -> dict[str, Any]:
        principal = _audit_scope(request)
        if principal.get("role") not in {"owner", "admin"} and principal.get("kind") != "admin_key" and not principal.get("local"):
            _deny_audit(principal.get("tenant_id"), principal, "audit_forbidden", request)
            raise HTTPException(403, "forbidden")
        if principal.get("kind") == "admin_key" and not has_scope(principal, "admin.audit"):
            _deny_audit(principal.get("tenant_id"), principal, "audit_forbidden", request)
            raise HTTPException(403, "forbidden")
        tenant = _tenant_scope(principal, tenant_id, request)
        start = _parse_time(date_from)
        finish = _parse_time(date_to, end=True)
        events = _call(
            lambda: identity.store.query_audit(
                tenant, date_from=start, date_to=finish, action=action, result=result,
                actor_type=actor_type, limit=limit,
            )
        )
        return {"audit": events, "total": len(events)}

    @router.get("/audit/export")
    async def export_audit(
        request: Request, format: str = "csv", tenant_id: str | None = None,
        date_from: str | None = Query(default=None, alias="from"),
        date_to: str | None = Query(default=None, alias="to"), action: str | None = None,
        result: str | None = None, actor_type: str | None = None,
    ) -> Response:
        principal = _audit_scope(request)
        if principal.get("kind") == "admin_key" and not has_scope(principal, "admin.audit"):
            _deny_audit(principal.get("tenant_id"), principal, "audit_forbidden", request)
            raise HTTPException(403, "forbidden")
        if principal.get("kind") != "admin_key" and principal.get("role") not in {"owner", "admin"} and not principal.get("local"):
            _deny_audit(principal.get("tenant_id"), principal, "audit_forbidden", request)
            raise HTTPException(403, "forbidden")
        if format not in {"csv", "json"}:
            raise HTTPException(400, "format must be csv or json")
        tenant = _tenant_scope(principal, tenant_id, request)
        start = _parse_time(date_from)
        finish = _parse_time(date_to, end=True)
        events = _call(
            lambda: identity.store.query_audit(
                tenant, date_from=start, date_to=finish, action=action, result=result,
                actor_type=actor_type, limit=500,
            )
        )
        filename = f"opentalos-audit-{tenant[:8]}-{datetime.datetime.now(datetime.UTC).strftime('%Y%m%d%H%M%S')}"
        if format == "json":
            payload = {
                "events": events, "exported_at": now_iso(),
                "filter": {"tenant_id": tenant, "from": start, "to": finish, "action": action, "result": result},
            }
            return JSONResponse(payload, headers={"Content-Disposition": f'attachment; filename="{filename}.json"'})
        columns = [
            "created_at", "tenant_id", "actor_type", "actor_member_id", "actor_label",
            "action", "target_type", "target_id", "result", "reason", "client_ip", "details",
        ]
        buffer = io.StringIO()
        writer = csv.writer(buffer)
        writer.writerow(columns)
        for event in events:
            row = []
            for column in columns:
                value = event.get(column)
                row.append(json.dumps(value, ensure_ascii=False) if column == "details" and not isinstance(value, str) else ("" if value is None else value))
            writer.writerow(row)
        return Response(
            content="\ufeff" + buffer.getvalue(),
            media_type="text/csv; charset=utf-8",
            headers={"Content-Disposition": f'attachment; filename="{filename}.csv"'},
        )

    # ---- platform identity config -------------------------------------
    @router.get("/config")
    async def get_identity_config(request: Request) -> dict[str, Any]:
        principal = _authorize(
            request, permission="identity.manage", scopes=("admin.oidc", "admin.keys", "admin.tenant"),
            force_recheck=False,
        )
        if not is_platform_principal(principal, billing):
            _deny_audit(principal.get("tenant_id"), principal, "platform_config_forbidden", request)
            raise HTTPException(403, "forbidden")
        return identity.get_config()

    @router.put("/config")
    async def put_identity_config(body: IdentityConfigBody, request: Request) -> dict[str, Any]:
        principal = _authorize(request, permission="identity.manage", scopes=("admin.tenant",))
        if not is_platform_principal(principal, billing):
            _deny_audit(principal.get("tenant_id"), principal, "platform_config_forbidden", request)
            raise HTTPException(403, "forbidden")
        return _call(
            lambda: identity.update_config(
                body.model_dump(exclude_unset=True), actor_type=principal.get("actor_type", "member"),
                actor_member_id=principal.get("member_id"), actor_label=principal.get("actor_label"),
                client_ip=client_ip(request),
            )
        )

    return router


def has_scope(principal: dict[str, Any], scope: str) -> bool:
    if principal.get("kind") != "admin_key":
        return True
    return scope in (principal.get("scopes") or [])
