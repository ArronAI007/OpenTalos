"""OIDC token exchange into constrained short-lived gateway keys (018 US2)."""

from __future__ import annotations

import datetime
import hashlib
import json
import time
import uuid
from typing import Any

from billing_platform.auth import BillingError

from identity_platform.jwt import JWKSCache, JWTError, decode_header, verify_jwt
from identity_platform.store import IdentityStore, now_iso


def _fingerprint(data: dict[str, Any]) -> str:
    relevant = {
        key: data.get(key) for key in (
            "ttl_seconds", "name", "allowed_models", "allowed_accounts", "allowed_groups",
            "allowed_mcp_servers", "scopes", "limits",
        )
    }
    return hashlib.sha256(
        json.dumps(relevant, sort_keys=True, ensure_ascii=False).encode("utf-8")
    ).hexdigest()


class TokenExchangeService:
    def __init__(self, store: IdentityStore, billing, issuers, jwks_cache: JWKSCache, *, clock=time.time) -> None:
        self.store = store
        self.billing = billing
        self.issuers = issuers
        self.jwks = jwks_cache
        self.clock = clock

    def _audit_denied(self, tenant_id: str | None, issuer: str | None, subject: str | None,
                      reason: str, *, result: str = "denied", client_ip: str | None = None) -> None:
        self.store.audit(
            self.billing, tenant_id, "token_exchange.denied",
            actor_type="oidc", actor_label=f"oidc:{(subject or 'unknown')[:24]}",
            result=result, reason=reason, client_ip=client_ip,
            details={"issuer": issuer, "subject": subject},
        )

    def exchange(
        self, token: str | None, data: dict[str, Any], *, client_ip: str | None = None,
        idempotency_key: str | None = None,
    ) -> dict[str, Any]:
        if not token:
            self._audit_denied(None, None, None, "missing_token", client_ip=client_ip)
            raise BillingError("missing OIDC token", status_code=401, code="invalid_token")
        try:
            _, unverified, _, _ = decode_header(token)
        except JWTError as error:
            self._audit_denied(None, None, None, error.code, client_ip=client_ip)
            raise BillingError(error.message, status_code=401, code=error.code) from error
        issuer = str(unverified.get("iss") or "").rstrip("/")
        provider_public = self.store.get_provider_by_issuer(issuer)
        if provider_public is None or not provider_public.get("enabled"):
            self._audit_denied(None, issuer, str(unverified.get("sub") or ""), "unknown_issuer", client_ip=client_ip)
            raise BillingError("token issuer is not configured", status_code=401, code="invalid_token")
        tenant_id = provider_public["tenant_id"]
        provider_raw = self.store.get_provider_raw(provider_public["id"])
        assert provider_raw is not None
        config = self.store.config()
        endpoints = self.jwks.endpoints(provider_raw)
        try:
            claims = verify_jwt(
                token,
                expected_issuer=str(provider_raw["issuer"]),
                client_id=str(provider_raw["client_id"]),
                jwks_cache=self.jwks,
                jwks_uri=endpoints.get("jwks_uri"),
                clock_skew=int(config["oidc_clock_skew_seconds"]),
                now=self.clock(),
                require_subject=True,
            )
        except JWTError as error:
            self.store.update_provider_health(
                provider_raw["id"], last_verify_error_at=now_iso(), last_error=error.message[:200]
            )
            self._audit_denied(tenant_id, issuer, str(unverified.get("sub") or ""), error.code,
                               result="failed", client_ip=client_ip)
            raise BillingError(error.message, status_code=401, code=error.code) from error
        self.store.update_provider_health(provider_raw["id"], last_verify_ok_at=now_iso())
        subject = str(claims.get("sub") or "")
        jti = str(claims.get("jti") or "").strip()
        if not jti:
            if bool(config["token_exchange_require_jti"]):
                self._audit_denied(tenant_id, issuer, subject, "jti_required", client_ip=client_ip)
                raise BillingError("token jti claim is required", status_code=400, code="jti_required")
            jti = "hash:" + hashlib.sha256(token.encode("utf-8")).hexdigest()[:32]
        if data.get("tenant_id") and data["tenant_id"] != tenant_id:
            self._audit_denied(tenant_id, issuer, subject, "tenant_mismatch", client_ip=client_ip)
            raise BillingError("tenant does not match token issuer", status_code=403, code="tenant_mismatch")
        tenant = self.billing.auth.get_tenant(tenant_id)
        if tenant["status"] != "active":
            self._audit_denied(tenant_id, issuer, subject, "tenant_suspended", client_ip=client_ip)
            raise BillingError("tenant suspended", status_code=403, code="tenant_suspended")
        idem = (idempotency_key or data.get("idempotency_key") or "").strip() or None
        fingerprint = _fingerprint(data)
        if idem:
            with self.store._connect() as connection:
                existing = connection.execute(
                    "SELECT * FROM token_exchange_records WHERE idempotency_key = ?", (idem,)
                ).fetchone()
            if existing is not None:
                if existing["request_fingerprint"] != fingerprint:
                    self._audit_denied(tenant_id, issuer, subject, "idempotency_conflict", client_ip=client_ip)
                    raise BillingError("idempotency key reused with different request", status_code=409, code="idempotency_conflict")
                key_row = self.issuers.access.get_key(existing["issued_key_id"] or "") or {}
                return {
                    "ok": True, "duplicate": True, "id": existing["issued_key_id"],
                    "tenant_id": tenant_id, "expires_at": key_row.get("expires_at"),
                    "source": "oidc", "scopes": key_row.get("scopes") or [],
                    "allowed_models": key_row.get("allowed_models") or [],
                    "idempotency_key": idem,
                }
        # rate limit per tenant+issuer+subject (last 60s)
        cutoff = datetime.datetime.fromtimestamp(self.clock() - 60, tz=datetime.UTC).isoformat()
        with self.store._connect() as connection:
            recent = connection.execute(
                "SELECT COUNT(*) FROM token_exchange_records WHERE tenant_id = ? AND issuer = ?"
                " AND subject = ? AND status = 'issued' AND created_at >= ?",
                (tenant_id, issuer, subject, cutoff),
            ).fetchone()[0]
        if int(recent) >= int(config["token_exchange_max_per_minute"]):
            self._audit_denied(tenant_id, issuer, subject, "rate_limited", client_ip=client_ip)
            raise BillingError("token exchange rate limit exceeded", status_code=429, code="rate_limited")
        # claims constraints
        claim_models = claims.get("allowed_models")
        requested_models = data.get("allowed_models") or []
        if isinstance(claim_models, list) and claim_models:
            if any(model not in claim_models for model in requested_models):
                self._audit_denied(tenant_id, issuer, subject, "scope_not_allowed", client_ip=client_ip)
                raise BillingError("allowed_models exceed token claims", status_code=403, code="scope_not_allowed")
        elif claim_models == []:
            self._audit_denied(tenant_id, issuer, subject, "scope_not_allowed", client_ip=client_ip)
            raise BillingError("token claims allow no models", status_code=403, code="scope_not_allowed")
        claim_scopes = claims.get("scopes") or claims.get("scope")
        if isinstance(claim_scopes, str):
            claim_scopes = claim_scopes.split()
        if isinstance(claim_scopes, list) and claim_scopes:
            requested_scopes = data.get("scopes") or ["chat.read"]
            if any(scope not in claim_scopes for scope in requested_scopes):
                self._audit_denied(tenant_id, issuer, subject, "scope_not_allowed", client_ip=client_ip)
                raise BillingError("scopes exceed token claims", status_code=403, code="scope_not_allowed")
        claim_ttl = claims.get("max_ttl_seconds")
        if claim_ttl is not None:
            try:
                if int(data.get("ttl_seconds") or config["short_key_default_ttl_seconds"]) > int(claim_ttl):
                    self._audit_denied(tenant_id, issuer, subject, "ttl_exceeds_limit", client_ip=client_ip)
                    raise BillingError("ttl exceeds token claim limit", status_code=400, code="ttl_exceeds_limit")
            except (TypeError, ValueError):
                pass
        record_id = uuid.uuid4().hex
        stamp = now_iso()
        try:
            with self.store.tx() as connection:
                connection.execute(
                    "INSERT INTO jti_replays (issuer, jti, subject, expires_at, used_at)"
                    " VALUES (?, ?, ?, ?, ?)",
                    (
                        issuer, jti, subject,
                        datetime.datetime.fromtimestamp(
                            float(claims.get("exp") or (self.clock() + 900)), tz=datetime.UTC
                        ).replace(microsecond=0).isoformat(),
                        stamp,
                    ),
                )
                connection.execute(
                    "INSERT INTO token_exchange_records"
                    " (id, tenant_id, issuer, subject, jti, idempotency_key, request_fingerprint,"
                    " requested_ttl_seconds, requested_scope_json, status, created_at)"
                    " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 'pending', ?)",
                    (
                        record_id, tenant_id, issuer, subject, jti, idem, fingerprint,
                        int(data.get("ttl_seconds") or config["short_key_default_ttl_seconds"]),
                        json.dumps(data.get("scopes") or ["chat.read"]), stamp,
                    ),
                )
        except Exception as error:
            if "UNIQUE" in str(error).upper() or "PRIMARY" in str(error).upper():
                self._audit_denied(tenant_id, issuer, subject, "replay_detected", client_ip=client_ip)
                raise BillingError("token jti already used", status_code=409, code="replay_detected") from error
            raise
        try:
            created = self.issuers.create_short_key(
                tenant_id,
                data,
                issuer_id=None,
                actor_type="oidc",
                actor_member_id=None,
                actor_label=f"oidc:{subject[:24]}",
                external_issuer=issuer,
                external_subject=subject,
                external_jti=jti,
            )
        except BillingError as error:
            with self.store.tx() as connection:
                connection.execute(
                    "UPDATE token_exchange_records SET status = 'rejected', reason = ? WHERE id = ?",
                    (error.code or error.detail, record_id),
                )
            self._audit_denied(tenant_id, issuer, subject, error.code or "rejected", client_ip=client_ip)
            raise
        with self.store.tx() as connection:
            connection.execute(
                "UPDATE token_exchange_records SET status = 'issued', issued_key_id = ?,"
                " reason = NULL WHERE id = ?",
                (created["id"], record_id),
            )
        self.store.audit(
            self.billing, tenant_id, "token_exchange.issued",
            actor_type="oidc", actor_label=f"oidc:{subject[:24]}",
            target_type="key", target_id=created["id"], client_ip=client_ip,
            details={"issuer": issuer, "sub": subject, "jti": jti, "idempotency_key": idem},
        )
        return {
            "key": created["key"], "id": created["id"], "name": created["name"],
            "prefix": created["prefix"], "tenant_id": tenant_id, "source": "oidc",
            "expires_at": created["expires_at"], "scopes": created["scopes"],
            "allowed_models": created["allowed_models"],
            "limits": created["limits"], "idempotency_key": idem, "duplicate": False,
        }
