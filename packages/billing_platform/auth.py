"""Tenant membership, password hashing, sessions and RBAC (017 US1)."""

from __future__ import annotations

import datetime
import hashlib
import hmac
import re
import secrets
import time
import uuid
from typing import Any

from billing_platform.store import BillingStore, now

ROLES = ("owner", "admin", "billing", "member", "viewer")

PERMISSIONS: dict[str, set[str]] = {
    "owner": {
        "billing.read", "usage.read", "gateway_keys.own", "gateway_keys.manage",
        "billing.manage", "pricing.manage", "invoices.manage", "members.manage",
        "platform.manage", "recharge.create", "tenant.manage", "identity.manage",
    },
    "admin": {
        "billing.read", "usage.read", "gateway_keys.own", "gateway_keys.manage",
        "billing.manage", "pricing.manage", "invoices.manage", "members.manage",
        "recharge.create", "identity.manage",
    },
    "billing": {"billing.read", "usage.read", "billing.manage", "invoices.manage", "recharge.create"},
    "member": {"billing.read", "usage.read", "gateway_keys.own", "recharge.create"},
    "viewer": {"billing.read", "usage.read"},
}

ALL_PERMISSIONS: tuple[str, ...] = tuple(sorted({p for perms in PERMISSIONS.values() for p in perms}))

_USERNAME_RE = re.compile(r"^[A-Za-z0-9._-]{3,64}$")
_SCRYPT_N, _SCRYPT_R, _SCRYPT_P = 2**14, 8, 1
_LOGIN_WINDOW_SECONDS = 300
_LOGIN_MAX_FAILURES = 10


class BillingError(RuntimeError):
    def __init__(self, detail: str, *, status_code: int = 400, code: str | None = None) -> None:
        super().__init__(detail)
        self.detail = detail
        self.status_code = status_code
        self.code = code


def hash_password(password: str) -> str:
    if not isinstance(password, str) or len(password) < 6:
        raise BillingError("password must be at least 6 characters", status_code=400)
    salt = secrets.token_bytes(16)
    digest = hashlib.scrypt(
        password.encode("utf-8"), salt=salt, n=_SCRYPT_N, r=_SCRYPT_R, p=_SCRYPT_P, dklen=32
    )
    return f"scrypt${_SCRYPT_N}${_SCRYPT_R}${_SCRYPT_P}${salt.hex()}${digest.hex()}"


def verify_password(password: str, encoded: str) -> bool:
    try:
        scheme, n, r, p, salt_hex, digest_hex = encoded.split("$")
        if scheme != "scrypt":
            return False
        digest = hashlib.scrypt(
            str(password).encode("utf-8"),
            salt=bytes.fromhex(salt_hex),
            n=int(n),
            r=int(r),
            p=int(p),
            dklen=len(bytes.fromhex(digest_hex)),
        )
    except (ValueError, TypeError):
        return False
    return hmac.compare_digest(digest.hex(), digest_hex)


def _token_hash(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def has_permission(role: str, permission: str) -> bool:
    return permission in PERMISSIONS.get(role, set())


def principal_for_member(member: dict[str, Any], tenant: dict[str, Any], *, local: bool = False) -> dict[str, Any]:
    role = "owner" if local else member["role"]
    return {
        "member_id": member.get("id") or member.get("member_id"),
        "member": member,
        "tenant_id": tenant["id"],
        "tenant": tenant,
        "role": role,
        "username": member.get("username"),
        "permissions": sorted(PERMISSIONS.get(role, set())),
        "local": local,
    }


class AuthService:
    def __init__(self, store: BillingStore, *, clock=time.time) -> None:
        self.store = store
        self._clock = clock
        self._login_failures: dict[str, list[float]] = {}
        self.session_rechecker = None
        self.tenant_created_hook = None
        self.tenant_created_hooks: list = []

    def _rate_limited(self, username: str) -> bool:
        cutoff = self._clock() - _LOGIN_WINDOW_SECONDS
        stamps = [stamp for stamp in self._login_failures.get(username, []) if stamp > cutoff]
        self._login_failures[username] = stamps
        return len(stamps) >= _LOGIN_MAX_FAILURES

    # ---- tenants -------------------------------------------------------
    def get_tenant(self, tenant_id: str) -> dict[str, Any]:
        with self.store._connect() as connection:
            row = connection.execute("SELECT * FROM tenants WHERE id = ?", (tenant_id,)).fetchone()
        if row is None:
            raise BillingError("tenant not found", status_code=404)
        return dict(row)

    def list_tenants(self) -> list[dict[str, Any]]:
        with self.store._connect() as connection:
            rows = connection.execute("SELECT * FROM tenants ORDER BY created_at").fetchall()
        return [dict(row) for row in rows]

    def create_tenant(
        self,
        *,
        name: str,
        currency: str | None = None,
        timezone: str = "",
        actor: dict[str, Any] | None = None,
        owner_username: str | None = None,
        owner_password: str | None = None,
    ) -> dict[str, Any]:
        clean = (name or "").strip()
        if not clean or len(clean) > 80:
            raise BillingError("tenant name must be 1-80 characters", status_code=400)
        currency = (currency or self.store.default_currency).strip().upper()
        if not re.fullmatch(r"[A-Z]{3}", currency):
            raise BillingError("currency must be a 3-letter code", status_code=400)
        tenant_id = uuid.uuid4().hex
        stamp = now()
        try:
            with self.store.tx() as connection:
                connection.execute(
                    "INSERT INTO tenants (id, name, status, currency, timezone, is_default, created_at, updated_at)"
                    " VALUES (?, ?, 'active', ?, ?, 0, ?, ?)",
                    (tenant_id, clean, currency, timezone, stamp, stamp),
                )
                connection.execute(
                    "INSERT INTO wallets (tenant_id, currency, updated_at) VALUES (?, ?, ?)",
                    (tenant_id, currency, stamp),
                )
        except Exception as error:  # sqlite unique violation
            if "UNIQUE" in str(error).upper():
                raise BillingError("tenant name already exists", status_code=409) from error
            raise
        if owner_username and owner_password:
            actor_principal = principal_for_member(
                {"id": None, "username": "platform"}, self.get_tenant(tenant_id), local=True
            )
            self.create_member(
                actor_principal,
                username=owner_username,
                display_name=owner_username,
                password=owner_password,
                role="owner",
            )
        tenant = self.get_tenant(tenant_id)
        self.store.audit(tenant_id, (actor or {}).get("member_id"), "tenant.create", {"name": clean, "currency": currency})
        if self.tenant_created_hook is not None:
            self.tenant_created_hook(tenant_id, actor or {})
        for hook in list(self.tenant_created_hooks):
            hook(tenant_id, actor or {})
        return tenant

    def update_tenant(self, principal: dict[str, Any], tenant_id: str, **changes: Any) -> dict[str, Any]:
        self.require(principal, "tenant.manage")
        if not principal.get("local") and principal.get("tenant_id") != tenant_id:
            raise BillingError("tenant not found", status_code=404)
        current = self.get_tenant(tenant_id)
        fields: list[str] = []
        values: list[Any] = []
        for key in ("name", "status", "currency", "timezone"):
            if key in changes and changes[key] is not None:
                value = changes[key]
                if key == "status" and value not in {"active", "suspended", "pending_delete"}:
                    raise BillingError("invalid tenant status", status_code=400)
                if key == "status" and value == "pending_delete":
                    self._assert_tenant_deletable(tenant_id)
                if key == "currency" and value != current["currency"]:
                    raise BillingError("currency cannot be changed after creation", status_code=400)
                if key == "currency":
                    value = str(value).upper()
                fields.append(f"{key} = ?")
                values.append(value)
        if not fields:
            return current
        fields.append("updated_at = ?")
        values.append(now())
        values.append(tenant_id)
        with self.store.tx() as connection:
            connection.execute(f"UPDATE tenants SET {', '.join(fields)} WHERE id = ?", values)
        self.store.audit(tenant_id, principal.get("member_id"), "tenant.update", {k: v for k, v in changes.items()})
        return self.get_tenant(tenant_id)

    def _assert_tenant_deletable(self, tenant_id: str) -> None:
        with self.store._connect() as connection:
            wallet = connection.execute(
                "SELECT balance_micros, frozen_micros, debt_micros FROM wallets WHERE tenant_id = ?",
                (tenant_id,),
            ).fetchone()
            pending = connection.execute(
                "SELECT COUNT(*) FROM payment_orders WHERE tenant_id = ? AND status = 'pending'",
                (tenant_id,),
            ).fetchone()[0]
            requested = connection.execute(
                "SELECT COUNT(*) FROM invoice_requests WHERE tenant_id = ? AND status = 'requested'",
                (tenant_id,),
            ).fetchone()[0]
            unsettled = connection.execute(
                "SELECT COUNT(*) FROM billing_charges WHERE tenant_id = ? AND status = 'reserved'",
                (tenant_id,),
            ).fetchone()[0]
        if wallet and (wallet["balance_micros"] or wallet["frozen_micros"] or wallet["debt_micros"]):
            raise BillingError("tenant has outstanding balance or debt", status_code=400)
        if pending or requested or unsettled:
            raise BillingError("tenant has unfinished orders, invoices or requests", status_code=400)

    # ---- members -------------------------------------------------------
    def _member_row(self, row) -> dict[str, Any]:
        payload = dict(row)
        payload.pop("password_hash", None)
        return payload

    def _get_member_by_id(self, member_id: str) -> dict[str, Any] | None:
        with self.store._connect() as connection:
            row = connection.execute(
                "SELECT * FROM tenant_members WHERE id = ?", (member_id,)
            ).fetchone()
        return None if row is None else dict(row)

    def list_members(self, tenant_id: str) -> list[dict[str, Any]]:
        with self.store._connect() as connection:
            rows = connection.execute(
                "SELECT * FROM tenant_members WHERE tenant_id = ? ORDER BY created_at",
                (tenant_id,),
            ).fetchall()
        return [self._member_row(row) for row in rows]

    def create_member(
        self,
        principal: dict[str, Any],
        *,
        username: str,
        display_name: str = "",
        password: str,
        role: str = "member",
        tenant_id: str | None = None,
    ) -> dict[str, Any]:
        target_tenant = tenant_id or principal["tenant_id"]
        if target_tenant != principal.get("tenant_id"):
            if not self.is_platform_admin(principal):
                raise BillingError("forbidden", status_code=403)
        else:
            self.require(principal, "members.manage")
        if role not in ROLES:
            raise BillingError(f"invalid role: {role}", status_code=400)
        if role == "owner" and target_tenant != principal.get("tenant_id") and not self.is_platform_admin(principal):
            raise BillingError("only platform admin can create the first owner", status_code=403)
        clean_username = (username or "").strip()
        if not _USERNAME_RE.fullmatch(clean_username):
            raise BillingError("username must be 3-64 chars [A-Za-z0-9._-]", status_code=400)
        member_id = uuid.uuid4().hex
        stamp = now()
        try:
            with self.store.tx() as connection:
                connection.execute(
                    "INSERT INTO tenant_members"
                    " (id, tenant_id, username, display_name, password_hash, role, status, created_at, updated_at)"
                    " VALUES (?, ?, ?, ?, ?, ?, 'active', ?, ?)",
                    (
                        member_id, target_tenant, clean_username, (display_name or clean_username)[:80],
                        hash_password(password), role, stamp, stamp,
                    ),
                )
        except Exception as error:
            if "UNIQUE" in str(error).upper():
                raise BillingError("username already exists", status_code=409) from error
            raise
        self.store.audit(target_tenant, principal.get("member_id"), "member.create", {"username": clean_username, "role": role})
        member = self._get_member_by_id(member_id)
        assert member is not None
        return self._member_row(member)

    def update_member(self, principal: dict[str, Any], member_id: str, **changes: Any) -> dict[str, Any]:
        self.require(principal, "members.manage")
        member = self._get_member_by_id(member_id)
        if member is None or member["tenant_id"] != principal.get("tenant_id"):
            raise BillingError("member not found", status_code=404)
        if principal.get("role") != "owner" and changes.get("role") == "owner":
            raise BillingError("only owner can grant owner role", status_code=403)
        new_role = changes.get("role", member["role"])
        new_status = changes.get("status", member["status"])
        if new_role not in ROLES:
            raise BillingError("invalid role", status_code=400)
        if new_status not in {"active", "disabled"}:
            raise BillingError("invalid status", status_code=400)
        if member["tenant_id"] == principal.get("tenant_id") and member["role"] == "owner" and (
            new_role != "owner" or new_status != "active"
        ):
            with self.store._connect() as connection:
                owners = connection.execute(
                    "SELECT COUNT(*) FROM tenant_members WHERE tenant_id = ? AND role = 'owner' AND status = 'active'",
                    (member["tenant_id"],),
                ).fetchone()[0]
            if owners <= 1:
                raise BillingError("tenant must keep at least one active owner", status_code=400)
        fields = ["display_name = ?", "role = ?", "status = ?", "updated_at = ?"]
        values: list[Any] = [
            changes.get("display_name", member["display_name"])[:80],
            new_role,
            new_status,
            now(),
        ]
        if changes.get("password"):
            fields.append("password_hash = ?")
            values.append(hash_password(changes["password"]))
        values.append(member_id)
        with self.store.tx() as connection:
            connection.execute(
                f"UPDATE tenant_members SET {', '.join(fields)} WHERE id = ?", values
            )
            if new_status == "disabled" or changes.get("password"):
                connection.execute(
                    "UPDATE member_sessions SET revoked_at = ? WHERE member_id = ? AND revoked_at IS NULL",
                    (now(), member_id),
                )
        if new_status == "disabled":
            self._revoke_owned_credentials(member["tenant_id"], member_id, principal.get("member_id"))
        self.store.audit(
            member["tenant_id"], principal.get("member_id"), "member.update",
            {"member_id": member_id, "role": new_role, "status": new_status},
        )
        updated = self._get_member_by_id(member_id)
        assert updated is not None
        return self._member_row(updated)

    def delete_member(self, principal: dict[str, Any], member_id: str) -> bool:
        self.require(principal, "members.manage")
        member = self._get_member_by_id(member_id)
        if member is None or member["tenant_id"] != principal.get("tenant_id"):
            raise BillingError("member not found", status_code=404)
        if member["role"] == "owner":
            with self.store._connect() as connection:
                owners = connection.execute(
                    "SELECT COUNT(*) FROM tenant_members WHERE tenant_id = ? AND role = 'owner' AND status = 'active'",
                    (member["tenant_id"],),
                ).fetchone()[0]
            if owners <= 1:
                raise BillingError("cannot remove the last active owner", status_code=400)
        with self.store.tx() as connection:
            connection.execute("UPDATE member_sessions SET revoked_at = ? WHERE member_id = ?", (now(), member_id))
            connection.execute("DELETE FROM tenant_members WHERE id = ?", (member_id,))
        self._revoke_owned_credentials(member["tenant_id"], member_id, principal.get("member_id"))
        self.store.audit(member["tenant_id"], principal.get("member_id"), "member.delete", {"member_id": member_id})
        return True

    def _revoke_owned_credentials(self, tenant_id: str, member_id: str, actor_id: str | None) -> None:
        with self.store.tx() as connection:
            tables = {
                row["name"]
                for row in connection.execute("SELECT name FROM sqlite_master WHERE type='table'")
            }
            revoked_keys = 0
            if "gateway_keys" in tables:
                cursor = connection.execute(
                    "UPDATE gateway_keys SET status = 'revoked', revoked_at = ?, updated_at = ?"
                    " WHERE created_by_member_id = ? AND status = 'active'",
                    (now(), now(), member_id),
                )
                revoked_keys += int(cursor.rowcount)
            if "issuer_keys" in tables:
                connection.execute(
                    "UPDATE issuer_keys SET status = 'revoked', revoked_at = ?"
                    " WHERE created_by_member_id = ? AND status = 'active'",
                    (now(), member_id),
                )
        if revoked_keys:
            self.store.audit(
                tenant_id, actor_id, "key.revoked",
                {"reason": "member_removed", "count": revoked_keys},
                actor_type="member", result="ok", reason="member_removed",
            )

    # ---- login / sessions ---------------------------------------------
    def _login_policy(self, tenant_id: str) -> dict[str, Any]:
        defaults = {
            "allow_local_password": 1, "allow_local_admin_fallback": 1, "enforce_sso": 0,
            "session_ttl_seconds": None,
        }
        with self.store._connect() as connection:
            tables = {
                r["name"] for r in connection.execute("SELECT name FROM sqlite_master WHERE type='table'")
            }
            if "tenant_login_policies" in tables:
                row = connection.execute(
                    "SELECT * FROM tenant_login_policies WHERE tenant_id = ?", (tenant_id,)
                ).fetchone()
                if row is not None:
                    defaults.update({
                        "allow_local_password": int(row["allow_local_password"]),
                        "allow_local_admin_fallback": int(row["allow_local_admin_fallback"]),
                        "enforce_sso": int(row["enforce_sso"]),
                        "session_ttl_seconds": row["session_ttl_seconds"],
                    })
            platform_fallback = 1
            if "identity_config" in tables:
                row = connection.execute(
                    "SELECT value FROM identity_config WHERE key = 'local_admin_fallback_enabled'"
                ).fetchone()
                if row is not None:
                    try:
                        import json as _json
                        platform_fallback = 1 if _json.loads(row["value"]) else 0
                    except Exception:  # noqa: BLE001
                        platform_fallback = 1
        defaults["platform_local_admin_fallback"] = platform_fallback
        return defaults

    def login(self, username: str, password: str, *, local_request: bool = False) -> dict[str, Any]:
        clean = (username or "").strip()
        if self._rate_limited(clean):
            raise BillingError("too many login attempts", status_code=429)
        with self.store._connect() as connection:
            row = connection.execute(
                "SELECT * FROM tenant_members WHERE username = ?", (clean,)
            ).fetchone()
        if row is None or not verify_password(password, row["password_hash"]):
            self._login_failures.setdefault(clean, []).append(self._clock())
            raise BillingError("invalid credentials", status_code=401)
        if row["status"] != "active":
            raise BillingError("invalid credentials", status_code=401)
        tenant = self.get_tenant(row["tenant_id"])
        if tenant["status"] != "active":
            raise BillingError("tenant suspended", status_code=403)
        policy = self._login_policy(tenant["id"])
        is_emergency_owner = (
            row["role"] == "owner" and tenant["id"] == self.store.default_tenant()["id"]
        )
        if policy["enforce_sso"] or not policy["allow_local_password"]:
            if is_emergency_owner:
                allowed = bool(
                    local_request
                    and policy["allow_local_admin_fallback"]
                    and policy["platform_local_admin_fallback"]
                )
            else:
                allowed = False
            if not allowed:
                raise BillingError(
                    "single sign-on is required for this tenant",
                    status_code=403, code="sso_required",
                )
        config = self.store.config()
        ttl = int(config.get("session_ttl_seconds") or 43200)
        token = secrets.token_urlsafe(32)
        session_id = uuid.uuid4().hex
        stamp = datetime.datetime.now(datetime.UTC)
        expires = (stamp + datetime.timedelta(seconds=ttl)).replace(microsecond=0).isoformat()
        with self.store.tx() as connection:
            connection.execute(
                "UPDATE tenant_members SET last_login_at = ? WHERE id = ?",
                (now(), row["id"]),
            )
            connection.execute(
                "INSERT INTO member_sessions (id, member_id, token_hash, created_at, expires_at)"
                " VALUES (?, ?, ?, ?, ?)",
                (session_id, row["id"], _token_hash(token), now(), expires),
            )
        self.store.audit(tenant["id"], row["id"], "member.login", {"username": clean})
        member = self._member_row(row)
        return {"token": token, "member": member, "tenant": tenant, "expires_at": expires}

    def issue_session_for_member(
        self,
        member_id: str,
        *,
        ttl_seconds: int | None = None,
        identity_id: str | None = None,
        access_token: str | None = None,
        actor_type: str = "oidc",
    ) -> dict[str, Any]:
        member = self._get_member_by_id(member_id)
        if member is None or member["status"] != "active":
            raise BillingError("invalid member", status_code=403)
        tenant = self.get_tenant(member["tenant_id"])
        if tenant["status"] != "active":
            raise BillingError("tenant suspended", status_code=403)
        policy = self._login_policy(tenant["id"])
        if policy.get("session_ttl_seconds"):
            ttl = int(policy["session_ttl_seconds"])
        elif ttl_seconds is not None:
            ttl = int(ttl_seconds)
        else:
            ttl = int(self.store.config().get("session_ttl_seconds") or 43200)
        token = secrets.token_urlsafe(32)
        session_id = uuid.uuid4().hex
        stamp = datetime.datetime.now(datetime.UTC).replace(microsecond=0)
        expires = (stamp + datetime.timedelta(seconds=max(60, ttl))).isoformat()
        with self.store.tx() as connection:
            connection.execute(
                "UPDATE tenant_members SET last_login_at = ? WHERE id = ?", (now(), member_id)
            )
            connection.execute(
                "INSERT INTO member_sessions"
                " (id, member_id, token_hash, created_at, expires_at, identity_id,"
                " oidc_access_token, last_recheck_at)"
                " VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    session_id, member_id, _token_hash(token), now(), expires,
                    identity_id, access_token, now(),
                ),
            )
        self.store.audit(
            tenant["id"], member_id, "login.sso", {"username": member["username"]},
            actor_type=actor_type,
        )
        return {
            "token": token, "member": self._member_row(member), "tenant": tenant,
            "expires_at": expires,
        }

    def purge_expired_sessions(self, moment: datetime.datetime | None = None) -> int:
        current = (moment or datetime.datetime.now(datetime.UTC)).replace(microsecond=0).isoformat()
        stamp = now()
        with self.store.tx() as connection:
            cursor = connection.execute(
                "UPDATE member_sessions SET revoked_at = ?"
                " WHERE revoked_at IS NULL AND expires_at <= ?",
                (stamp, current),
            )
            return int(cursor.rowcount)

    def logout(self, token: str | None) -> None:
        if not token:
            return
        with self.store._connect() as connection:
            connection.execute(
                "UPDATE member_sessions SET revoked_at = ? WHERE token_hash = ? AND revoked_at IS NULL",
                (now(), _token_hash(token)),
            )

    def authenticate_token(self, token: str | None, *, force_recheck: bool = False) -> dict[str, Any]:
        if not token:
            raise BillingError("authentication required", status_code=401)
        with self.store._connect() as connection:
            row = connection.execute(
                "SELECT * FROM member_sessions WHERE token_hash = ?", (_token_hash(token),)
            ).fetchone()
        if row is None or row["revoked_at"]:
            raise BillingError("invalid session", status_code=401)
        try:
            expires = datetime.datetime.fromisoformat(row["expires_at"])
        except ValueError as error:
            raise BillingError("invalid session", status_code=401) from error
        if expires <= datetime.datetime.now(datetime.UTC):
            raise BillingError("session expired", status_code=401)
        member = self._get_member_by_id(row["member_id"])
        if member is None or member["status"] != "active":
            raise BillingError("invalid session", status_code=401)
        tenant = self.get_tenant(member["tenant_id"])
        if tenant["status"] != "active":
            raise BillingError("tenant suspended", status_code=403)
        if row["identity_id"] and self.session_rechecker is not None:
            valid, new_role = self.session_rechecker(member, dict(row), force_recheck)
            if not valid:
                with self.store.tx() as connection:
                    connection.execute(
                        "UPDATE member_sessions SET revoked_at = ? WHERE id = ?", (now(), row["id"])
                    )
                raise BillingError("session revoked", status_code=401, code="session_revoked")
            if new_role and new_role != member["role"] and new_role in ROLES and new_role != "owner":
                with self.store.tx() as connection:
                    connection.execute(
                        "UPDATE tenant_members SET role = ?, updated_at = ? WHERE id = ?",
                        (new_role, now(), member["id"]),
                    )
                member = {**member, "role": new_role}
        now_stamp = now()
        with self.store._connect() as connection:
            connection.execute(
                "UPDATE member_sessions SET last_seen_at = ? WHERE id = ?", (now_stamp, row["id"])
            )
        return principal_for_member(member, tenant)

    def local_principal(self) -> dict[str, Any]:
        tenant = self.store.default_tenant()
        member = {"id": "local", "username": "local", "display_name": "Local administrator", "role": "owner"}
        return principal_for_member(member, tenant, local=True)

    def is_platform_admin(self, principal: dict[str, Any]) -> bool:
        if principal.get("local"):
            return True
        if not has_permission(principal.get("role", ""), "platform.manage"):
            return False
        return principal.get("tenant_id") == self.store.default_tenant()["id"]

    def require(self, principal: dict[str, Any], permission: str) -> None:
        if permission == "platform.manage":
            if not self.is_platform_admin(principal):
                raise BillingError("forbidden", status_code=403)
            return
        if not has_permission(principal.get("role", ""), permission):
            raise BillingError("forbidden", status_code=403)

    def list_audit(self, tenant_id: str, *, limit: int = 100) -> list[dict[str, Any]]:
        with self.store._connect() as connection:
            rows = connection.execute(
                "SELECT * FROM tenant_audit_log WHERE tenant_id = ? ORDER BY created_at DESC LIMIT ?",
                (tenant_id, max(1, min(limit, 500))),
            ).fetchall()
        return [dict(row) for row in rows]
