"""Identity storage schema and low-level helpers (018)."""

from __future__ import annotations

import contextlib
import json
import sqlite3
import uuid
from collections.abc import Iterator
from pathlib import Path
from typing import Any

from storage.sqlite import connect

DEFAULT_CONFIG: dict[str, Any] = {
    "short_key_default_ttl_seconds": 900,
    "short_key_max_ttl_seconds": 86400,
    "oidc_session_recheck_seconds": 300,
    "oidc_clock_skew_seconds": 60,
    "short_key_expiry_notice_seconds": 3600,
    "local_admin_fallback_enabled": True,
    "token_exchange_max_per_minute": 60,
    "jwks_cache_ttl_seconds": 3600,
    "token_exchange_require_jti": True,
    "short_key_allow_admin_scopes": False,
    "short_key_expires_inflight": False,
}

_SCHEMA = """
CREATE TABLE IF NOT EXISTS identity_config (
  key TEXT PRIMARY KEY,
  value TEXT NOT NULL,
  updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS tenant_login_policies (
  tenant_id TEXT PRIMARY KEY,
  allow_local_password INTEGER NOT NULL DEFAULT 1,
  allow_local_admin_fallback INTEGER NOT NULL DEFAULT 1,
  enforce_sso INTEGER NOT NULL DEFAULT 0,
  session_recheck_seconds INTEGER NOT NULL DEFAULT 300,
  session_ttl_seconds INTEGER,
  recheck_strict INTEGER NOT NULL DEFAULT 0,
  updated_at TEXT NOT NULL,
  updated_by_member_id TEXT
);
CREATE TABLE IF NOT EXISTS oidc_providers (
  id TEXT PRIMARY KEY,
  tenant_id TEXT NOT NULL UNIQUE,
  name TEXT NOT NULL,
  issuer TEXT NOT NULL,
  client_id TEXT NOT NULL,
  client_secret TEXT,
  token_auth_method TEXT NOT NULL DEFAULT 'client_secret_basic',
  scopes TEXT NOT NULL DEFAULT 'openid profile email',
  redirect_uri TEXT NOT NULL,
  jwks_uri TEXT,
  authorization_endpoint TEXT,
  token_endpoint TEXT,
  userinfo_endpoint TEXT,
  subject_claim TEXT NOT NULL DEFAULT 'sub',
  email_claim TEXT NOT NULL DEFAULT 'email',
  username_claim TEXT NOT NULL DEFAULT 'preferred_username',
  role_claim TEXT NOT NULL DEFAULT 'groups',
  role_mapping TEXT NOT NULL DEFAULT '[]',
  max_auto_role TEXT NOT NULL DEFAULT 'member',
  default_role TEXT NOT NULL DEFAULT 'viewer',
  provisioning_mode TEXT NOT NULL DEFAULT 'auto_create',
  enabled INTEGER NOT NULL DEFAULT 0,
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL,
  updated_by_member_id TEXT
);
CREATE TABLE IF NOT EXISTS oidc_login_transactions (
  state TEXT PRIMARY KEY,
  tenant_id TEXT NOT NULL,
  provider_id TEXT NOT NULL,
  nonce TEXT NOT NULL,
  code_verifier TEXT NOT NULL,
  redirect_uri TEXT NOT NULL,
  created_at TEXT NOT NULL,
  expires_at TEXT NOT NULL,
  used_at TEXT,
  return_to TEXT NOT NULL DEFAULT '/billing'
);
CREATE TABLE IF NOT EXISTS external_identities (
  id TEXT PRIMARY KEY,
  tenant_id TEXT NOT NULL,
  member_id TEXT NOT NULL,
  issuer TEXT NOT NULL,
  subject TEXT NOT NULL,
  email TEXT,
  status TEXT NOT NULL DEFAULT 'active',
  created_at TEXT NOT NULL,
  last_login_at TEXT,
  last_recheck_at TEXT,
  UNIQUE(tenant_id, issuer, subject)
);
CREATE TABLE IF NOT EXISTS issuer_keys (
  id TEXT PRIMARY KEY,
  tenant_id TEXT NOT NULL,
  name TEXT NOT NULL,
  key_prefix TEXT NOT NULL,
  key_hash TEXT NOT NULL UNIQUE,
  allowed_models TEXT NOT NULL DEFAULT '[]',
  allowed_accounts TEXT NOT NULL DEFAULT '[]',
  allowed_groups TEXT NOT NULL DEFAULT '[]',
  allowed_mcp_servers TEXT NOT NULL DEFAULT '[]',
  allowed_scopes TEXT NOT NULL DEFAULT '["chat.read"]',
  max_ttl_seconds INTEGER NOT NULL DEFAULT 900,
  limits TEXT NOT NULL DEFAULT '{}',
  status TEXT NOT NULL DEFAULT 'active',
  cascade_derived INTEGER NOT NULL DEFAULT 1,
  created_by_member_id TEXT,
  created_at TEXT NOT NULL,
  revoked_at TEXT,
  last_used_at TEXT,
  note TEXT,
  UNIQUE(tenant_id, name)
);
CREATE TABLE IF NOT EXISTS oidc_provider_health (
  provider_id TEXT PRIMARY KEY,
  discovery_fetched_at TEXT,
  jwks_fetched_at TEXT,
  last_verify_ok_at TEXT,
  last_verify_error_at TEXT,
  last_error TEXT,
  jwks_kid_count INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS jti_replays (
  issuer TEXT NOT NULL,
  jti TEXT NOT NULL,
  subject TEXT,
  expires_at TEXT NOT NULL,
  used_at TEXT NOT NULL,
  PRIMARY KEY(issuer, jti)
);
CREATE TABLE IF NOT EXISTS token_exchange_records (
  id TEXT PRIMARY KEY,
  tenant_id TEXT NOT NULL,
  issuer TEXT NOT NULL,
  subject TEXT NOT NULL,
  jti TEXT NOT NULL,
  idempotency_key TEXT UNIQUE,
  request_fingerprint TEXT,
  issued_key_id TEXT,
  requested_ttl_seconds INTEGER,
  requested_scope_json TEXT,
  status TEXT NOT NULL,
  reason TEXT,
  created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS key_expiry_notices (
  key_id TEXT NOT NULL,
  threshold_seconds INTEGER NOT NULL,
  notified_at TEXT NOT NULL,
  PRIMARY KEY(key_id, threshold_seconds)
);
"""


def now_sql() -> str:
    import datetime

    return datetime.datetime.now(datetime.UTC).replace(microsecond=0).isoformat()


def now_iso() -> str:
    return now_sql()


class IdentityStore:
    def __init__(self, path: Path | str) -> None:
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self._connect() as connection:
            connection.executescript(_SCHEMA)
            for key, value in DEFAULT_CONFIG.items():
                connection.execute(
                    "INSERT OR IGNORE INTO identity_config (key, value, updated_at) VALUES (?, ?, ?)",
                    (key, json.dumps(value), now_iso()),
                )

    def _connect(self) -> sqlite3.Connection:
        return connect(self.path)

    @contextlib.contextmanager
    def tx(self) -> Iterator[sqlite3.Connection]:
        connection = self._connect()
        try:
            connection.execute("BEGIN IMMEDIATE")
            yield connection
            connection.commit()
        except Exception:
            connection.rollback()
            raise
        finally:
            connection.close()

    def config(self) -> dict[str, Any]:
        with self._connect() as connection:
            rows = connection.execute("SELECT key, value FROM identity_config").fetchall()
        result = dict(DEFAULT_CONFIG)
        for row in rows:
            try:
                result[row["key"]] = json.loads(row["value"])
            except (TypeError, json.JSONDecodeError):
                result[row["key"]] = row["value"]
        return result

    def set_config(self, key: str, value: Any) -> None:
        if key not in DEFAULT_CONFIG:
            raise ValueError(f"unknown identity config: {key}")
        with self._connect() as connection:
            connection.execute(
                "INSERT INTO identity_config (key, value, updated_at) VALUES (?, ?, ?)"
                " ON CONFLICT(key) DO UPDATE SET value = excluded.value, updated_at = excluded.updated_at",
                (key, json.dumps(value, ensure_ascii=False), now_iso()),
            )

    def audit(
        self,
        billing,
        tenant_id: str | None,
        action: str,
        *,
        actor_type: str = "system",
        actor_member_id: str | None = None,
        actor_label: str | None = None,
        target_type: str | None = None,
        target_id: str | None = None,
        result: str = "ok",
        reason: str | None = None,
        client_ip: str | None = None,
        details: dict[str, Any] | None = None,
    ) -> None:
        billing.store.audit(
            tenant_id, actor_member_id, action, details or {},
            actor_type=actor_type, actor_label=actor_label,
            target_type=target_type, target_id=target_id,
            result=result, reason=reason, client_ip=client_ip,
        )

    def query_audit(
        self,
        tenant_id: str | None,
        *,
        date_from: str | None = None,
        date_to: str | None = None,
        action: str | None = None,
        result: str | None = None,
        actor_type: str | None = None,
        limit: int = 100,
    ) -> list[dict[str, Any]]:
        clauses: list[str] = []
        values: list[Any] = []
        if tenant_id is not None:
            clauses.append("tenant_id = ?")
            values.append(tenant_id)
        if date_from:
            clauses.append("created_at >= ?")
            values.append(date_from)
        if date_to:
            clauses.append("created_at < ?")
            values.append(date_to)
        if action:
            clauses.append("action = ?")
            values.append(action)
        if result:
            clauses.append("result = ?")
            values.append(result)
        if actor_type:
            clauses.append("actor_type = ?")
            values.append(actor_type)
        where = f" WHERE {' AND '.join(clauses)}" if clauses else ""
        values.append(max(1, min(int(limit), 500)))
        with self._connect() as connection:
            rows = connection.execute(
                f"SELECT * FROM tenant_audit_log{where} ORDER BY created_at DESC, rowid DESC LIMIT ?",
                values,
            ).fetchall()
        return [self._audit_row(row) for row in rows]

    def _audit_row(self, row) -> dict[str, Any]:
        payload = dict(row)
        try:
            payload["details"] = json.loads(payload.get("details") or "{}")
        except (TypeError, json.JSONDecodeError):
            payload["details"] = {}
        payload["actor_member_id"] = payload.get("actor_member_id")
        return payload

    # ---- login policy --------------------------------------------------
    def get_login_policy(self, tenant_id: str) -> dict[str, Any]:
        with self._connect() as connection:
            row = connection.execute(
                "SELECT * FROM tenant_login_policies WHERE tenant_id = ?", (tenant_id,)
            ).fetchone()
        defaults = {
            "tenant_id": tenant_id, "allow_local_password": 1, "allow_local_admin_fallback": 1,
            "enforce_sso": 0, "session_recheck_seconds": int(DEFAULT_CONFIG["oidc_session_recheck_seconds"]),
            "session_ttl_seconds": None, "recheck_strict": 0, "updated_at": None,
            "updated_by_member_id": None,
        }
        if row is None:
            return {**defaults, "persisted": False}
        payload = dict(row)
        for key in ("allow_local_password", "allow_local_admin_fallback", "enforce_sso", "recheck_strict"):
            payload[key] = bool(payload[key])
        payload["persisted"] = True
        return payload

    def upsert_login_policy(self, tenant_id: str, policy: dict[str, Any], actor_member_id: str | None = None) -> dict[str, Any]:
        with self.tx() as connection:
            connection.execute(
                "INSERT INTO tenant_login_policies"
                " (tenant_id, allow_local_password, allow_local_admin_fallback, enforce_sso,"
                " session_recheck_seconds, session_ttl_seconds, recheck_strict, updated_at, updated_by_member_id)"
                " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)"
                " ON CONFLICT(tenant_id) DO UPDATE SET allow_local_password = excluded.allow_local_password,"
                " allow_local_admin_fallback = excluded.allow_local_admin_fallback, enforce_sso = excluded.enforce_sso,"
                " session_recheck_seconds = excluded.session_recheck_seconds,"
                " session_ttl_seconds = excluded.session_ttl_seconds, recheck_strict = excluded.recheck_strict,"
                " updated_at = excluded.updated_at, updated_by_member_id = excluded.updated_by_member_id",
                (
                    tenant_id, int(policy["allow_local_password"]), int(policy["allow_local_admin_fallback"]),
                    int(policy["enforce_sso"]), int(policy["session_recheck_seconds"]),
                    policy.get("session_ttl_seconds"), int(policy.get("recheck_strict", 0)),
                    now_iso(), actor_member_id,
                ),
            )
        return self.get_login_policy(tenant_id)

    # ---- external identities ------------------------------------------
    def _identity_row(self, row) -> dict[str, Any]:
        return dict(row)

    def list_identities(self, tenant_id: str) -> list[dict[str, Any]]:
        with self._connect() as connection:
            rows = connection.execute(
                "SELECT i.*, m.username, m.display_name, m.role, m.status AS member_status"
                " FROM external_identities i LEFT JOIN tenant_members m ON m.id = i.member_id"
                " WHERE i.tenant_id = ? ORDER BY i.created_at DESC",
                (tenant_id,),
            ).fetchall()
        return [self._identity_row(row) for row in rows]

    def get_identity_by_subject(self, tenant_id: str, issuer: str, subject: str) -> dict[str, Any] | None:
        with self._connect() as connection:
            row = connection.execute(
                "SELECT * FROM external_identities WHERE tenant_id = ? AND issuer = ? AND subject = ?"
                " AND status = 'active'",
                (tenant_id, issuer, subject),
            ).fetchone()
        return None if row is None else dict(row)

    def get_identity(self, tenant_id: str, identity_id: str) -> dict[str, Any] | None:
        with self._connect() as connection:
            row = connection.execute(
                "SELECT * FROM external_identities WHERE tenant_id = ? AND id = ?",
                (tenant_id, identity_id),
            ).fetchone()
        return None if row is None else dict(row)

    def create_identity(
        self, tenant_id: str, member_id: str, issuer: str, subject: str, email: str | None
    ) -> dict[str, Any]:
        identity_id = uuid.uuid4().hex
        stamp = now_iso()
        with self.tx() as connection:
            connection.execute(
                "INSERT INTO external_identities"
                " (id, tenant_id, member_id, issuer, subject, email, status, created_at, last_login_at)"
                " VALUES (?, ?, ?, ?, ?, ?, 'active', ?, ?)",
                (identity_id, tenant_id, member_id, issuer, subject, email, stamp, stamp),
            )
        return self.get_identity(tenant_id, identity_id) or {}

    def touch_identity(self, identity_id: str, *, role_check: bool = False, email: str | None = None) -> None:
        stamp = now_iso()
        with self.tx() as connection:
            if role_check:
                connection.execute(
                    "UPDATE external_identities SET last_login_at = ?, last_recheck_at = ?,"
                    " email = COALESCE(?, email) WHERE id = ?",
                    (stamp, stamp, email, identity_id),
                )
            else:
                connection.execute(
                    "UPDATE external_identities SET last_recheck_at = ?, email = COALESCE(?, email)"
                    " WHERE id = ?",
                    (stamp, email, identity_id),
                )

    def unbind_identity(self, tenant_id: str, identity_id: str) -> dict[str, Any]:
        with self.tx() as connection:
            row = connection.execute(
                "SELECT * FROM external_identities WHERE tenant_id = ? AND id = ?",
                (tenant_id, identity_id),
            ).fetchone()
            if row is None:
                raise ValueError("identity not found")
            if row["status"] != "active":
                raise ValueError("identity already unbound")
            connection.execute(
                "UPDATE external_identities SET status = 'unbound' WHERE id = ?", (identity_id,)
            )
        result = self.get_identity(tenant_id, identity_id)
        return result or {"id": identity_id, "status": "unbound"}

    # ---- providers -----------------------------------------------------
    def _provider_row(self, row) -> dict[str, Any]:
        payload = dict(row)
        payload["client_secret_set"] = bool(payload.pop("client_secret", None))
        try:
            payload["role_mapping"] = json.loads(payload.get("role_mapping") or "[]")
        except (TypeError, json.JSONDecodeError):
            payload["role_mapping"] = []
        payload["enabled"] = bool(payload["enabled"])
        return payload

    def get_provider_by_tenant(self, tenant_id: str) -> dict[str, Any] | None:
        with self._connect() as connection:
            row = connection.execute(
                "SELECT * FROM oidc_providers WHERE tenant_id = ?", (tenant_id,)
            ).fetchone()
        return None if row is None else self._provider_row(row)

    def get_provider_raw(self, provider_id: str) -> dict[str, Any] | None:
        with self._connect() as connection:
            row = connection.execute(
                "SELECT * FROM oidc_providers WHERE id = ?", (provider_id,)
            ).fetchone()
        return None if row is None else dict(row)

    def get_provider_by_issuer(self, issuer: str) -> dict[str, Any] | None:
        normalized = issuer.rstrip("/")
        with self._connect() as connection:
            row = connection.execute(
                "SELECT * FROM oidc_providers WHERE enabled = 1"
            ).fetchall()
        for candidate in row:
            if str(candidate["issuer"]).rstrip("/") == normalized:
                return self._provider_row(candidate)
        return None

    def list_providers(self) -> list[dict[str, Any]]:
        with self._connect() as connection:
            rows = connection.execute("SELECT * FROM oidc_providers ORDER BY created_at").fetchall()
        return [self._provider_row(row) for row in rows]

    def upsert_provider(self, tenant_id: str, data: dict[str, Any], actor_member_id: str | None = None) -> dict[str, Any]:
        stamp = now_iso()
        with self._connect() as connection:
            existing = connection.execute(
                "SELECT * FROM oidc_providers WHERE tenant_id = ?", (tenant_id,)
            ).fetchone()
        provider_id = existing["id"] if existing else uuid.uuid4().hex
        secret = data.get("client_secret", None)
        clear_secret = bool(data.get("clear_client_secret"))
        if clear_secret:
            secret_value = None
        elif secret:
            secret_value = secret
        elif existing is not None:
            secret_value = existing["client_secret"]
        else:
            secret_value = None
        role_mapping = data.get("role_mapping")
        if isinstance(role_mapping, str):
            role_mapping_json = role_mapping
        else:
            role_mapping_json = json.dumps(role_mapping or [], ensure_ascii=False)
        with self.tx() as connection:
            if existing is None:
                connection.execute(
                    "INSERT INTO oidc_providers"
                    " (id, tenant_id, name, issuer, client_id, client_secret, token_auth_method,"
                    " scopes, redirect_uri, jwks_uri, authorization_endpoint, token_endpoint,"
                    " userinfo_endpoint, subject_claim, email_claim, username_claim, role_claim,"
                    " role_mapping, max_auto_role, default_role, provisioning_mode, enabled,"
                    " created_at, updated_at, updated_by_member_id)"
                    " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (
                        provider_id, tenant_id, data["name"], data["issuer"], data["client_id"],
                        secret_value, data.get("token_auth_method", "client_secret_basic"),
                        data.get("scopes", "openid profile email"), data["redirect_uri"],
                        data.get("jwks_uri"), data.get("authorization_endpoint"),
                        data.get("token_endpoint"), data.get("userinfo_endpoint"),
                        data.get("subject_claim", "sub"), data.get("email_claim", "email"),
                        data.get("username_claim", "preferred_username"), data.get("role_claim", "groups"),
                        role_mapping_json, data.get("max_auto_role", "member"),
                        data.get("default_role", "viewer"), data.get("provisioning_mode", "auto_create"),
                        int(bool(data.get("enabled", True))), stamp, stamp, actor_member_id,
                    ),
                )
            else:
                connection.execute(
                    "UPDATE oidc_providers SET name = ?, issuer = ?, client_id = ?, client_secret = ?,"
                    " token_auth_method = ?, scopes = ?, redirect_uri = ?, jwks_uri = ?,"
                    " authorization_endpoint = ?, token_endpoint = ?, userinfo_endpoint = ?,"
                    " subject_claim = ?, email_claim = ?, username_claim = ?, role_claim = ?,"
                    " role_mapping = ?, max_auto_role = ?, default_role = ?, provisioning_mode = ?,"
                    " enabled = ?, updated_at = ?, updated_by_member_id = ? WHERE id = ?",
                    (
                        data["name"], data["issuer"], data["client_id"], secret_value,
                        data.get("token_auth_method", "client_secret_basic"),
                        data.get("scopes", "openid profile email"), data["redirect_uri"],
                        data.get("jwks_uri"), data.get("authorization_endpoint"),
                        data.get("token_endpoint"), data.get("userinfo_endpoint"),
                        data.get("subject_claim", "sub"), data.get("email_claim", "email"),
                        data.get("username_claim", "preferred_username"), data.get("role_claim", "groups"),
                        role_mapping_json, data.get("max_auto_role", "member"),
                        data.get("default_role", "viewer"), data.get("provisioning_mode", "auto_create"),
                        int(bool(data.get("enabled", True))), stamp, actor_member_id, provider_id,
                    ),
                )
        return self.get_provider_by_tenant(tenant_id) or {}

    def provider_health(self, provider_id: str) -> dict[str, Any]:
        with self._connect() as connection:
            row = connection.execute(
                "SELECT * FROM oidc_provider_health WHERE provider_id = ?", (provider_id,)
            ).fetchone()
        if row is None:
            return {"provider_id": provider_id, "jwks_kid_count": 0, "last_error": None}
        return dict(row)

    def update_provider_health(self, provider_id: str, **fields: Any) -> None:
        allowed = {
            "discovery_fetched_at", "jwks_fetched_at", "last_verify_ok_at",
            "last_verify_error_at", "last_error", "jwks_kid_count",
        }
        columns = [key for key in fields if key in allowed]
        if not columns:
            return
        with self.tx() as connection:
            connection.execute(
                "INSERT OR IGNORE INTO oidc_provider_health (provider_id) VALUES (?)", (provider_id,)
            )
            assignments = ", ".join(f"{column} = ?" for column in columns)
            connection.execute(
                f"UPDATE oidc_provider_health SET {assignments} WHERE provider_id = ?",
                [fields[column] for column in columns] + [provider_id],
            )

    # ---- login transactions -------------------------------------------
    def create_transaction(self, **kw: Any) -> dict[str, Any]:
        with self.tx() as connection:
            connection.execute(
                "INSERT INTO oidc_login_transactions"
                " (state, tenant_id, provider_id, nonce, code_verifier, redirect_uri, created_at, expires_at, return_to)"
                " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    kw["state"], kw["tenant_id"], kw["provider_id"], kw["nonce"], kw["code_verifier"],
                    kw["redirect_uri"], kw["created_at"], kw["expires_at"], kw.get("return_to", "/billing"),
                ),
            )
        return self.get_transaction(kw["state"]) or {}

    def get_transaction(self, state: str) -> dict[str, Any] | None:
        with self._connect() as connection:
            row = connection.execute(
                "SELECT * FROM oidc_login_transactions WHERE state = ?", (state,)
            ).fetchone()
        return None if row is None else dict(row)

    def consume_transaction(self, state: str) -> bool:
        with self.tx() as connection:
            cursor = connection.execute(
                "UPDATE oidc_login_transactions SET used_at = ? WHERE state = ? AND used_at IS NULL",
                (now_iso(), state),
            )
            return cursor.rowcount == 1
