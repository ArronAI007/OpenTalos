"""External identity resolution, provisioning and role mapping (018 US1)."""

from __future__ import annotations

import re
import secrets
import uuid
from typing import Any

from billing_platform.auth import BillingError, hash_password

from identity_platform.store import IdentityStore, now_iso

ROLE_ORDER = {"viewer": 0, "member": 1, "billing": 2, "admin": 3, "owner": 4}
AUTO_ROLES = ("viewer", "member", "billing", "admin")
_USERNAME_RE = re.compile(r"[^A-Za-z0-9._-]+")


def claim_value(claims: dict[str, Any], path: str) -> Any:
    current: Any = claims
    for part in str(path or "").split("."):
        if isinstance(current, dict) and part in current:
            current = current[part]
        else:
            return None
    return current


def _matches(claim_val: Any, rule: dict[str, Any]) -> bool:
    values = claim_val if isinstance(claim_val, list) else [claim_val]
    values = [str(value) for value in values if value is not None]
    equals = rule.get("equals")
    contains = rule.get("contains")
    if equals is not None:
        return any(value == str(equals) for value in values)
    if contains is not None:
        needle = str(contains)
        return any(needle == value or needle in value for value in values)
    return False


def map_role(provider: dict[str, Any], claims: dict[str, Any]) -> str:
    """Compute member role from OIDC provider mapping with strict caps (never owner)."""
    max_role = provider.get("max_auto_role") or "member"
    if max_role not in AUTO_ROLES:
        max_role = "member"
    default_role = provider.get("default_role") or "viewer"
    if default_role not in AUTO_ROLES:
        default_role = "viewer"
    candidates: list[str] = []
    for rule in provider.get("role_mapping") or []:
        if not isinstance(rule, dict):
            continue
        role = str(rule.get("role") or "")
        if role not in AUTO_ROLES:
            continue  # owner and unknown roles can never be granted via SSO
        value = claim_value(claims, str(rule.get("claim") or provider.get("role_claim") or "groups"))
        if _matches(value, rule):
            candidates.append(role)
    if not candidates:
        return default_role if ROLE_ORDER[default_role] <= ROLE_ORDER[max_role] else max_role
    highest = max(candidates, key=lambda role: ROLE_ORDER[role])
    return highest if ROLE_ORDER[highest] <= ROLE_ORDER[max_role] else max_role


def _safe_username(raw: str, sub: str) -> str:
    base = _USERNAME_RE.sub("-", (raw or "").strip()).strip("-._")
    if len(base) < 3:
        base = "sso-" + re.sub(r"[^A-Za-z0-9]", "", sub)[:16]
    base = base[:48]
    if len(base) < 3:
        base = "sso-user"
    return base


class IdentityResolver:
    def __init__(self, store: IdentityStore, billing) -> None:
        self.store = store
        self.billing = billing

    def _member_by_id(self, member_id: str) -> dict[str, Any] | None:
        return self.billing.auth._get_member_by_id(member_id)

    def resolve(
        self,
        provider: dict[str, Any],
        claims: dict[str, Any],
        *,
        actor_label: str | None = None,
        client_ip: str | None = None,
    ) -> tuple[dict[str, Any], dict[str, Any], str]:
        tenant_id = provider["tenant_id"]
        issuer = str(provider["issuer"]).rstrip("/")
        subject = str(claim_value(claims, provider.get("subject_claim") or "sub") or "").strip()
        if not subject:
            raise BillingError("missing subject claim", status_code=401, code="invalid_token")
        email = claim_value(claims, provider.get("email_claim") or "email")
        email_text = str(email).strip()[:200] if email else None
        username_raw = claim_value(claims, provider.get("username_claim") or "preferred_username")
        username_hint = str(username_raw or (email_text.split("@")[0] if email_text else "") or subject)
        role = map_role(provider, claims)

        existing = self.store.get_identity_by_subject(tenant_id, issuer, subject)
        if existing is not None:
            member = self._member_by_id(existing["member_id"])
            if member is None or member["status"] != "active":
                raise BillingError("member is not active", status_code=403, code="member_disabled")
            self.store.touch_identity(existing["id"], email=email_text)
            self.store.audit(
                self.billing, tenant_id, "login.sso",
                actor_type="oidc", actor_member_id=member["id"],
                actor_label=actor_label or f"oidc:{existing['id'][:8]}",
                target_type="member", target_id=member["id"], client_ip=client_ip,
                details={"issuer": issuer, "sub": subject, "role": member["role"]},
            )
            return existing, member, role

        mode = provider.get("provisioning_mode") or "auto_create"
        if mode == "reject":
            self._deny(tenant_id, issuer, subject, "provisioning_rejected", actor_label, client_ip)
            raise BillingError("external identity is not bound", status_code=403, code="identity_not_bound")
        if mode == "bind_only":
            with self.store._connect() as connection:
                member_row = connection.execute(
                    "SELECT * FROM tenant_members WHERE tenant_id = ? AND status = 'active'"
                    " AND (username = ? OR username = ?) LIMIT 1",
                    (tenant_id, username_hint, email_text or username_hint),
                ).fetchone()
            if member_row is None:
                self._deny(tenant_id, issuer, subject, "identity_not_bound", actor_label, client_ip)
                raise BillingError("external identity is not bound", status_code=403, code="identity_not_bound")
            member_id = member_row["id"]
            identity = self.store.create_identity(tenant_id, member_id, issuer, subject, email_text)
            member = self._member_by_id(member_id)
            assert member is not None
            self.store.touch_identity(identity["id"], email=email_text)
            self.store.audit(
                self.billing, tenant_id, "oidc.bind",
                actor_type="oidc", actor_member_id=member_id,
                actor_label=actor_label or f"oidc:{subject[:24]}",
                target_type="member", target_id=member_id, client_ip=client_ip,
                details={"issuer": issuer, "sub": subject, "mode": "bind_only"},
            )
            return identity, member, role

        # auto_create
        username = _safe_username(username_hint, subject)
        with self.store._connect() as connection:
            existing_username = connection.execute(
                "SELECT 1 FROM tenant_members WHERE username = ?", (username,)
            ).fetchone()
        if existing_username is not None:
            username = f"{username[:40]}-{uuid.uuid4().hex[:6]}"
        member_id = uuid.uuid4().hex
        stamp = now_iso()
        try:
            with self.store.tx() as connection:
                connection.execute(
                    "INSERT INTO tenant_members"
                    " (id, tenant_id, username, display_name, password_hash, role, status, created_at, updated_at)"
                    " VALUES (?, ?, ?, ?, ?, ?, 'active', ?, ?)",
                    (
                        member_id, tenant_id, username, username[:80],
                        hash_password(secrets.token_urlsafe(24)), role, stamp, stamp,
                    ),
                )
        except Exception as error:
            raise BillingError("cannot provision member", status_code=409) from error
        identity = self.store.create_identity(tenant_id, member_id, issuer, subject, email_text)
        member = self._member_by_id(member_id)
        assert member is not None
        self.store.audit(
            self.billing, tenant_id, "member.create",
            actor_type="oidc", actor_member_id=member_id,
            actor_label=actor_label or f"oidc:{subject[:24]}",
            target_type="member", target_id=member_id, client_ip=client_ip,
            details={"username": username, "role": role, "issuer": issuer, "sub": subject},
        )
        self.store.audit(
            self.billing, tenant_id, "login.sso",
            actor_type="oidc", actor_member_id=member_id,
            actor_label=actor_label or f"oidc:{subject[:24]}",
            target_type="member", target_id=member_id, client_ip=client_ip,
            details={"issuer": issuer, "sub": subject, "role": role},
        )
        return identity, member, role

    def _deny(self, tenant_id: str, issuer: str, subject: str, reason: str, actor_label, client_ip) -> None:
        self.store.audit(
            self.billing, tenant_id, "login.denied",
            actor_type="oidc", actor_label=actor_label or f"oidc:{subject[:24]}",
            result="denied", reason=reason, client_ip=client_ip,
            details={"issuer": issuer, "sub": subject},
        )

    def list_identities(self, tenant_id: str) -> list[dict[str, Any]]:
        identities = self.store.list_identities(tenant_id)
        for item in identities:
            if item.get("email"):
                local, _, domain = str(item["email"]).partition("@")
                item["email"] = f"{local[:2]}***@{domain}" if domain else "***"
        return identities

    def bind(self, tenant_id: str, *, member_id: str, subject: str, email: str | None = None, actor_member_id=None, actor_label=None):
        member = self._member_by_id(member_id)
        if member is None or member["tenant_id"] != tenant_id:
            raise BillingError("member not found", status_code=404)
        provider = self.store.get_provider_by_tenant(tenant_id)
        if provider is None:
            raise BillingError("OIDC provider is not configured", status_code=400, code="oidc_not_configured")
        issuer = str(provider["issuer"]).rstrip("/")
        subject = (subject or "").strip()
        if not subject:
            raise BillingError("subject is required", status_code=400)
        try:
            identity = self.store.create_identity(tenant_id, member_id, issuer, subject, email)
        except Exception as error:
            if "UNIQUE" in str(error).upper():
                raise BillingError("external identity is already bound", status_code=409) from error
            raise
        self.store.audit(
            self.billing, tenant_id, "oidc.bind",
            actor_type="member", actor_member_id=actor_member_id, actor_label=actor_label,
            target_type="member", target_id=member_id,
            details={"issuer": issuer, "sub": subject, "identity_id": identity["id"]},
        )
        return identity

    def unbind(self, tenant_id: str, identity_id: str, *, actor_member_id=None, actor_label=None):
        try:
            identity = self.store.unbind_identity(tenant_id, identity_id)
        except ValueError as error:
            if "already" in str(error):
                raise BillingError("external identity is already unbound", status_code=409) from error
            raise BillingError("identity not found", status_code=404) from error
        self.store.audit(
            self.billing, tenant_id, "oidc.unbind",
            actor_type="member", actor_member_id=actor_member_id, actor_label=actor_label,
            target_type="member", target_id=identity.get("member_id"),
            details={"identity_id": identity_id},
        )
        return identity
