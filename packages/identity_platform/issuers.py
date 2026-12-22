"""Issuer keys and short-lived gateway key lifecycle (018 US2/US3)."""

from __future__ import annotations

import datetime
import hashlib
import json
import secrets
import uuid
from typing import Any

from billing_platform.auth import BillingError
from gateway_access.store import GatewayAccessStore

from identity_platform.store import IdentityStore, now_iso

LIMIT_KEYS = (
    "daily_requests", "weekly_requests", "monthly_requests",
    "token_limit", "cost_limit_micros", "cache_limit", "concurrency_limit",
    "rpm", "tpm",
)
SCOPE_ERROR = "admin_scope_denied"


def _hash_key(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def _parse_iso(value: str | None, field: str) -> str | None:
    if not value:
        return None
    try:
        parsed = datetime.datetime.fromisoformat(str(value))
    except ValueError as error:
        raise BillingError(f"{field} must be an ISO timestamp", status_code=400) from error
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=datetime.UTC)
    return parsed.astimezone(datetime.UTC).replace(microsecond=0).isoformat()


def _now_dt() -> datetime.datetime:
    return datetime.datetime.now(datetime.UTC).replace(microsecond=0)


def _now() -> str:
    return _now_dt().isoformat()


def _covered_by(requested: list[str], allowed: list[str]) -> bool:
    import fnmatch

    for item in requested:
        if not any(
            item == pattern or ("*" in pattern and fnmatch.fnmatchcase(item, pattern))
            for pattern in allowed
        ):
            return False
    return True


def _string_list(value: Any, field: str) -> list[str]:
    if value is None:
        return []
    if not isinstance(value, list) or any(not isinstance(item, str) for item in value):
        raise BillingError(f"{field} must be a list of strings", status_code=400)
    return [item.strip() for item in value if item.strip()]


def _has_admin_scope(scopes: list[str]) -> bool:
    return any(scope == "admin" or scope.startswith("admin.") for scope in scopes)


class IssuerService:
    def __init__(self, store: IdentityStore, billing, access: GatewayAccessStore) -> None:
        self.store = store
        self.billing = billing
        self.access = access

    # ---- issuer keys ---------------------------------------------------
    def _issuer_row(self, row) -> dict[str, Any]:
        payload = dict(row)
        for field in ("allowed_models", "allowed_accounts", "allowed_groups", "allowed_mcp_servers", "allowed_scopes"):
            try:
                payload[field] = json.loads(payload.get(field) or "[]")
            except (TypeError, json.JSONDecodeError):
                payload[field] = []
        try:
            payload["limits"] = json.loads(payload.get("limits") or "{}")
        except (TypeError, json.JSONDecodeError):
            payload["limits"] = {}
        payload["cascade_derived"] = bool(payload.get("cascade_derived", 1))
        payload.pop("key_hash", None)
        return payload

    def get_issuer(self, tenant_id: str, issuer_id: str) -> dict[str, Any]:
        with self.store._connect() as connection:
            row = connection.execute(
                "SELECT * FROM issuer_keys WHERE id = ? AND tenant_id = ?",
                (issuer_id, tenant_id),
            ).fetchone()
        if row is None:
            raise BillingError("issuer not found", status_code=404)
        return self._issuer_row(row)

    def list_issuers(self, tenant_id: str | None = None) -> list[dict[str, Any]]:
        with self.store._connect() as connection:
            if tenant_id:
                rows = connection.execute(
                    "SELECT * FROM issuer_keys WHERE tenant_id = ? ORDER BY created_at DESC", (tenant_id,)
                ).fetchall()
            else:
                rows = connection.execute(
                    "SELECT * FROM issuer_keys ORDER BY created_at DESC"
                ).fetchall()
        return [self._issuer_row(row) for row in rows]

    def create_issuer(
        self,
        tenant_id: str,
        data: dict[str, Any],
        *,
        actor_type: str = "member",
        actor_member_id: str | None = None,
        actor_label: str | None = None,
    ) -> dict[str, Any]:
        config = self.store.config()
        name = str(data.get("name") or "").strip()
        if not name or len(name) > 80:
            raise BillingError("issuer name must be 1-80 characters", status_code=400)
        max_ttl = int(data.get("max_ttl_seconds") or config["short_key_default_ttl_seconds"])
        platform_max = int(config["short_key_max_ttl_seconds"])
        if max_ttl < 60 or max_ttl > platform_max:
            raise BillingError("max_ttl_seconds out of range", status_code=400, code="ttl_exceeds_limit")
        scopes = _string_list(data.get("allowed_scopes") or ["chat.read"], "allowed_scopes")
        if not scopes:
            raise BillingError("allowed_scopes must not be empty", status_code=400)
        if _has_admin_scope(scopes):
            raise BillingError("issuer scopes cannot include admin scopes", status_code=403, code="admin_scope_denied")
        allowed = {
            field: _string_list(data.get(field), field)
            for field in ("allowed_models", "allowed_accounts", "allowed_groups", "allowed_mcp_servers")
        }
        limits = data.get("limits") or {}
        if not isinstance(limits, dict):
            raise BillingError("limits must be an object", status_code=400)
        clean_limits: dict[str, int] = {}
        for key, value in limits.items():
            if key not in LIMIT_KEYS:
                raise BillingError(f"unsupported limit {key}", status_code=400)
            if value is None:
                continue
            if not isinstance(value, (int, float)) or isinstance(value, bool) or int(value) < 0:
                raise BillingError(f"limit {key} must be non-negative", status_code=400)
            if key in {"rpm", "tpm"} and int(value) < 1:
                raise BillingError(f"limit {key} must be positive", status_code=400)
            clean_limits[key] = int(value)
        issuer_id = uuid.uuid4().hex
        plaintext = "ok_issuer_" + secrets.token_urlsafe(32)
        try:
            with self.store.tx() as connection:
                connection.execute(
                    "INSERT INTO issuer_keys"
                    " (id, tenant_id, name, key_prefix, key_hash, allowed_models, allowed_accounts,"
                    " allowed_groups, allowed_mcp_servers, allowed_scopes, max_ttl_seconds, limits,"
                    " status, cascade_derived, created_by_member_id, created_at, note)"
                    " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'active', ?, ?, ?, ?)",
                    (
                        issuer_id, tenant_id, name, plaintext[:12], _hash_key(plaintext),
                        json.dumps(allowed["allowed_models"]), json.dumps(allowed["allowed_accounts"]),
                        json.dumps(allowed["allowed_groups"]), json.dumps(allowed["allowed_mcp_servers"]),
                        json.dumps(scopes), max_ttl, json.dumps(clean_limits),
                        int(bool(data.get("cascade_derived", True))), actor_member_id, now_iso(),
                        str(data.get("note") or "")[:200] or None,
                    ),
                )
        except Exception as error:
            if "UNIQUE" in str(error).upper():
                raise BillingError("issuer name already exists", status_code=409) from error
            raise
        self.store.audit(
            self.billing, tenant_id, "issuer.created",
            actor_type=actor_type, actor_member_id=actor_member_id, actor_label=actor_label,
            target_type="issuer", target_id=issuer_id,
            details={"name": name, "max_ttl_seconds": max_ttl, "prefix": plaintext[:12]},
        )
        row = self.get_issuer(tenant_id, issuer_id)
        row.pop("key_hash", None)
        row["key"] = plaintext
        return row

    def update_issuer(
        self, tenant_id: str, issuer_id: str, changes: dict[str, Any], *,
        actor_type: str = "member", actor_member_id: str | None = None, actor_label: str | None = None,
    ) -> dict[str, Any]:
        current = self.get_issuer(tenant_id, issuer_id)
        if current["status"] != "active":
            raise BillingError("issuer is revoked", status_code=409)
        config = self.store.config()
        fields: list[str] = []
        values: list[Any] = []
        if "name" in changes and changes["name"] is not None:
            name = str(changes["name"]).strip()
            if not name or len(name) > 80:
                raise BillingError("invalid issuer name", status_code=400)
            fields.append("name = ?")
            values.append(name)
        if changes.get("max_ttl_seconds") is not None:
            max_ttl = int(changes["max_ttl_seconds"])
            if max_ttl < 60 or max_ttl > int(config["short_key_max_ttl_seconds"]):
                raise BillingError("max_ttl_seconds out of range", status_code=400, code="ttl_exceeds_limit")
            fields.append("max_ttl_seconds = ?")
            values.append(max_ttl)
        for field in ("allowed_models", "allowed_accounts", "allowed_groups", "allowed_mcp_servers"):
            if field in changes and changes[field] is not None:
                fields.append(f"{field} = ?")
                values.append(json.dumps(_string_list(changes[field], field)))
        if "allowed_scopes" in changes and changes["allowed_scopes"] is not None:
            scopes = _string_list(changes["allowed_scopes"], "allowed_scopes")
            if not scopes:
                raise BillingError("allowed_scopes must not be empty", status_code=400)
            if _has_admin_scope(scopes):
                raise BillingError("issuer scopes cannot include admin scopes", status_code=403, code="admin_scope_denied")
            fields.append("allowed_scopes = ?")
            values.append(json.dumps(scopes))
        if "limits" in changes and changes["limits"] is not None:
            limits = changes["limits"]
            if not isinstance(limits, dict):
                raise BillingError("limits must be an object", status_code=400)
            clean: dict[str, int] = {}
            for key, value in limits.items():
                if key not in LIMIT_KEYS:
                    raise BillingError(f"unsupported limit {key}", status_code=400)
                if value is not None:
                    if isinstance(value, bool) or int(value) < 0:
                        raise BillingError(f"limit {key} must be non-negative", status_code=400)
                    if key in {"rpm", "tpm"} and int(value) < 1:
                        raise BillingError(f"limit {key} must be positive", status_code=400)
                    clean[key] = int(value)
            fields.append("limits = ?")
            values.append(json.dumps(clean))
        if "cascade_derived" in changes and changes["cascade_derived"] is not None:
            fields.append("cascade_derived = ?")
            values.append(int(bool(changes["cascade_derived"])))
        if fields:
            values.append(issuer_id)
            with self.store.tx() as connection:
                connection.execute(f"UPDATE issuer_keys SET {', '.join(fields)} WHERE id = ?", values)
        self.store.audit(
            self.billing, tenant_id, "issuer.updated",
            actor_type=actor_type, actor_member_id=actor_member_id, actor_label=actor_label,
            target_type="issuer", target_id=issuer_id, details={"changed": sorted(k for k in changes if changes[k] is not None)},
        )
        return self.get_issuer(tenant_id, issuer_id)

    def revoke_issuer(
        self, tenant_id: str, issuer_id: str, *, cascade: bool | None = None,
        actor_type: str = "member", actor_member_id: str | None = None, actor_label: str | None = None,
    ) -> dict[str, Any]:
        issuer = self.get_issuer(tenant_id, issuer_id)
        if issuer["status"] == "revoked":
            return {"ok": True, "duplicate": True, "revoked_keys": 0}
        cascade_effective = issuer["cascade_derived"] if cascade is None else bool(cascade)
        stamp = now_iso()
        revoked_ids: list[str] = []
        with self.store.tx() as connection:
            connection.execute(
                "UPDATE issuer_keys SET status = 'revoked', revoked_at = ? WHERE id = ?",
                (stamp, issuer_id),
            )
            if cascade_effective:
                rows = connection.execute(
                    "SELECT id FROM gateway_keys WHERE issuer_key_id = ? AND status = 'active'",
                    (issuer_id,),
                ).fetchall()
                revoked_ids = [row["id"] for row in rows]
                if revoked_ids:
                    connection.execute(
                        "UPDATE gateway_keys SET status = 'revoked', revoked_at = ?, updated_at = ?"
                        " WHERE issuer_key_id = ? AND status = 'active'",
                        (stamp, stamp, issuer_id),
                    )
        self.store.audit(
            self.billing, tenant_id, "issuer.revoked",
            actor_type=actor_type, actor_member_id=actor_member_id, actor_label=actor_label,
            target_type="issuer", target_id=issuer_id, reason="issuer_revoked",
            details={"cascade": cascade_effective, "revoked_keys": len(revoked_ids)},
        )
        for key_id in revoked_ids:
            self.store.audit(
                self.billing, tenant_id, "key.revoked",
                actor_type=actor_type, actor_member_id=actor_member_id, actor_label=actor_label,
                target_type="key", target_id=key_id, reason="issuer_revoked",
                details={"issuer_id": issuer_id},
            )
        return {"ok": True, "duplicate": False, "revoked_keys": len(revoked_ids), "ids": revoked_ids}

    # ---- short-lived keys ---------------------------------------------
    def _load_issuer_for_signing(self, tenant_id: str, issuer_principal_id: str) -> dict[str, Any]:
        issuer = self.get_issuer(tenant_id, issuer_principal_id)
        if issuer["status"] != "active":
            raise BillingError("issuer is revoked", status_code=401)
        return issuer

    def create_short_key(
        self,
        tenant_id: str,
        data: dict[str, Any],
        *,
        issuer_id: str | None = None,
        actor_type: str = "member",
        actor_member_id: str | None = None,
        actor_label: str | None = None,
        external_issuer: str | None = None,
        external_subject: str | None = None,
        external_jti: str | None = None,
        allow_platform_admin_scopes: bool = False,
    ) -> dict[str, Any]:
        config = self.store.config()
        issuer = self._load_issuer_for_signing(tenant_id, issuer_id) if issuer_id else None
        platform_max = int(config["short_key_max_ttl_seconds"])
        default_ttl = int(config["short_key_default_ttl_seconds"])
        ttl = int(data.get("ttl_seconds") or default_ttl)
        max_ttl = platform_max
        if issuer is not None:
            max_ttl = min(platform_max, int(issuer["max_ttl_seconds"]))
        if ttl < 60 or ttl > max_ttl:
            raise BillingError("ttl_seconds out of allowed range", status_code=400, code="ttl_exceeds_limit")
        scopes = _string_list(data.get("scopes") or ["chat.read"], "scopes")
        if not scopes:
            raise BillingError("scopes must not be empty", status_code=400)
        if _has_admin_scope(scopes):
            allowed_admin = bool(config.get("short_key_allow_admin_scopes")) and allow_platform_admin_scopes
            if not allowed_admin:
                raise BillingError("short-lived keys cannot include admin scopes", status_code=403, code="admin_scope_denied")
            if issuer is not None:
                raise BillingError("issuer keys cannot issue admin scopes", status_code=403, code="admin_scope_denied")
        if issuer is not None:
            issuer_scopes = set(issuer["allowed_scopes"])
            if any(scope not in issuer_scopes for scope in scopes):
                raise BillingError("scopes exceed issuer allowed_scopes", status_code=403, code="scope_not_allowed")
        allowed: dict[str, list[str]] = {}
        for field in ("allowed_models", "allowed_accounts", "allowed_groups", "allowed_mcp_servers"):
            requested = _string_list(data.get(field), field)
            if issuer is not None:
                issuer_allowed = issuer[field]
                if issuer_allowed:
                    if not requested:
                        requested = list(issuer_allowed)
                    elif not _covered_by(requested, issuer_allowed):
                        raise BillingError(f"{field} exceeds issuer scope", status_code=403, code="scope_not_allowed")
            allowed[field] = requested
        limits = data.get("limits") or {}
        if limits is None:
            limits = {}
        if not isinstance(limits, dict):
            raise BillingError("limits must be an object", status_code=400)
        clean_limits: dict[str, int | None] = {}
        issuer_limits = (issuer or {}).get("limits") or {}
        for key in LIMIT_KEYS:
            requested = limits.get(key)
            cap = issuer_limits.get(key) if issuer is not None else None
            if requested is not None:
                if not isinstance(requested, (int, float)) or isinstance(requested, bool) or int(requested) < 0:
                    raise BillingError(f"limit {key} must be non-negative", status_code=400)
                requested_int = int(requested)
                if key in {"rpm", "tpm"} and requested_int < 1:
                    raise BillingError(f"limit {key} must be positive", status_code=400)
                if cap is not None and requested_int > int(cap):
                    raise BillingError(f"limit {key} exceeds issuer limit", status_code=400, code="limit_exceeds_issuer")
                if issuer is not None and cap is None:
                    # issuer has no cap for this limit: allow only if <= platform? no platform cap; allow any
                    pass
                clean_limits[key] = requested_int
            else:
                if cap is not None:
                    raise BillingError(
                        f"limit {key} must be specified within issuer limit", status_code=400, code="limit_exceeds_issuer"
                    )
                clean_limits[key] = None
        for key in limits:
            if key not in LIMIT_KEYS:
                raise BillingError(f"unsupported limit {key}", status_code=400)
        expires_at = (_now_dt() + datetime.timedelta(seconds=ttl)).isoformat()
        name = str(data.get("name") or f"short-{uuid.uuid4().hex[:8]}")[:80]
        source = "issuer" if issuer is not None else ("oidc" if external_issuer else "manual")
        attempts = 0
        while True:
            attempts += 1
            try:
                created = self.access.create_key(
                    name=name if attempts == 1 else f"{name[:60]}-{uuid.uuid4().hex[:4]}",
                    scopes=scopes,
                    allowed_models=allowed["allowed_models"],
                    allowed_accounts=allowed["allowed_accounts"],
                    allowed_groups=allowed["allowed_groups"],
                    allowed_mcp_servers=allowed["allowed_mcp_servers"],
                    daily_requests=clean_limits.get("daily_requests"),
                    weekly_requests=clean_limits.get("weekly_requests"),
                    monthly_requests=clean_limits.get("monthly_requests"),
                    token_limit=clean_limits.get("token_limit"),
                    cost_limit_micros=clean_limits.get("cost_limit_micros"),
                    cache_limit=clean_limits.get("cache_limit"),
                    concurrency_limit=clean_limits.get("concurrency_limit"),
                    rpm=clean_limits.get("rpm"),
                    tpm=clean_limits.get("tpm"),
                    tenant_id=tenant_id,
                    created_by_member_id=actor_member_id,
                    expires_at=expires_at,
                    source=source,
                    issuer_key_id=issuer_id,
                    external_issuer=external_issuer,
                    external_subject=external_subject,
                    external_jti=external_jti,
                )
                break
            except ValueError as error:
                if "already exists" in str(error) and attempts < 5:
                    continue
                raise BillingError(str(error), status_code=400) from error
        self.store.audit(
            self.billing, tenant_id, "key.issued",
            actor_type=actor_type, actor_member_id=actor_member_id, actor_label=actor_label,
            target_type="key", target_id=created["id"],
            details={
                "prefix": created.get("key_prefix"), "source": source, "ttl_seconds": ttl,
                "issuer_key_id": issuer_id, "scopes": scopes,
            },
        )
        return {
            "key": created["key"], "id": created["id"], "name": created["name"],
            "prefix": created.get("key_prefix"), "expires_at": expires_at,
            "tenant_id": tenant_id, "source": source, "scopes": scopes,
            "allowed_models": allowed["allowed_models"], "allowed_accounts": allowed["allowed_accounts"],
            "allowed_groups": allowed["allowed_groups"], "allowed_mcp_servers": allowed["allowed_mcp_servers"],
            "limits": {key: value for key, value in clean_limits.items() if value is not None},
        }

    def list_keys(
        self, tenant_id: str, *, state: str | None = None, source: str | None = None,
        issuer_id: str | None = None, limit: int = 100,
    ) -> list[dict[str, Any]]:
        keys = self.access.list_keys(tenant_id=tenant_id)
        result: list[dict[str, Any]] = []
        now = _now()
        for key in keys:
            key_state = key.get("state") or "active"
            if state and key_state != state:
                continue
            if source and key.get("source") != source:
                continue
            if issuer_id and key.get("issuer_key_id") != issuer_id:
                continue
            if "created_at" in key and "state" in key and key.get("expires_at"):
                expires = key["expires_at"]
                if key_state == "active" and expires <= now:
                    key_state = "expired"
            item = {k: v for k, v in key.items() if k not in {"key_hash"}}
            item["state"] = key_state
            result.append(item)
        return result[: max(1, min(int(limit), 500))]

    def expiring_keys(self, tenant_id: str, *, within_seconds: int = 3600) -> list[dict[str, Any]]:
        horizon = (_now_dt() + datetime.timedelta(seconds=max(1, int(within_seconds)))).isoformat()
        now = _now()
        result = []
        for key in self.access.list_keys(tenant_id=tenant_id):
            if key.get("status") != "active":
                continue
            expires = key.get("expires_at")
            if expires and now < expires <= horizon:
                item = dict(key)
                item["state"] = "expiring"
                result.append(item)
        return result

    def rotate_key(
        self, tenant_id: str, key_id: str, *, grace_seconds: int = 0,
        actor_type: str = "member", actor_member_id: str | None = None,
        actor_label: str | None = None, ttl_seconds: int | None = None,
        issuer_id: str | None = None,
    ) -> dict[str, Any]:
        old = self.access.get_key(key_id)
        if old is None or old.get("tenant_id") != tenant_id:
            raise BillingError("key not found", status_code=404)
        if old.get("status") != "active":
            raise BillingError("key is not active", status_code=409)
        if issuer_id and old.get("issuer_key_id") != issuer_id:
            raise BillingError("key not found", status_code=404)
        config = self.store.config()
        old_expires = old.get("expires_at")
        remaining = max(60, int(config["short_key_default_ttl_seconds"]))
        if old_expires:
            try:
                remaining = max(60, int((datetime.datetime.fromisoformat(old_expires) - _now_dt()).total_seconds()))
            except ValueError:
                pass
        ttl = min(ttl_seconds or remaining, remaining, int(config["short_key_max_ttl_seconds"]))
        issuer_row = None
        if old.get("issuer_key_id"):
            issuer_row = self.get_issuer(tenant_id, old["issuer_key_id"])
            ttl = min(ttl, int(issuer_row["max_ttl_seconds"]))
        payload = {
            "ttl_seconds": max(60, ttl),
            "name": old.get("name"),
            "scopes": old.get("scopes"),
            "allowed_models": old.get("allowed_models"),
            "allowed_accounts": old.get("allowed_accounts"),
            "allowed_groups": old.get("allowed_groups"),
            "allowed_mcp_servers": old.get("allowed_mcp_servers"),
            "limits": {
                key: old.get(key) for key in LIMIT_KEYS if old.get(key) is not None
            },
        }
        new_key = self.create_short_key(
            tenant_id, payload, issuer_id=old.get("issuer_key_id"),
            actor_type=actor_type, actor_member_id=actor_member_id, actor_label=actor_label,
            external_issuer=old.get("external_issuer"), external_subject=old.get("external_subject"),
        )
        grace = max(0, min(int(grace_seconds or 0), 3600))
        if grace > 0:
            new_expires = (_now_dt() + datetime.timedelta(seconds=grace)).isoformat()
            with self.store.tx() as connection:
                connection.execute(
                    "UPDATE gateway_keys SET expires_at = ?, rotated_from_key_id = ? WHERE id = ?",
                    (new_expires, old["id"], new_key["id"]),
                )
        else:
            self.access.revoke_key(key_id)
            with self.store.tx() as connection:
                connection.execute(
                    "UPDATE gateway_keys SET rotated_from_key_id = ?, revoked_at = ? WHERE id = ?",
                    (old["id"], _now(), new_key["id"]),
                )
        self.store.audit(
            self.billing, tenant_id, "key.rotated",
            actor_type=actor_type, actor_member_id=actor_member_id, actor_label=actor_label,
            target_type="key", target_id=new_key["id"],
            details={"old_key_id": key_id, "grace_seconds": grace},
        )
        return new_key

    def revoke_key(
        self, tenant_id: str, key_id: str, *, issuer_id: str | None = None,
        actor_type: str = "member", actor_member_id: str | None = None,
        actor_label: str | None = None, reason: str = "manual",
    ) -> dict[str, Any]:
        key = self.access.get_key(key_id)
        if key is None or key.get("tenant_id") != tenant_id:
            raise BillingError("key not found", status_code=404)
        if issuer_id and key.get("issuer_key_id") != issuer_id:
            raise BillingError("key not found", status_code=404)
        if key.get("status") == "revoked":
            return {"ok": True, "duplicate": True}
        self.access.revoke_key(key_id)
        self.store.audit(
            self.billing, tenant_id, "key.revoked",
            actor_type=actor_type, actor_member_id=actor_member_id, actor_label=actor_label,
            target_type="key", target_id=key_id, reason=reason,
            details={"prefix": key.get("key_prefix"), "source": key.get("source")},
        )
        return {"ok": True, "duplicate": False}

    def bulk_revoke(
        self, tenant_id: str, *, issuer_id: str | None = None, source: str | None = None,
        expires_before: str | None = None,
        actor_type: str = "member", actor_member_id: str | None = None, actor_label: str | None = None,
        reason: str = "bulk_revoke",
    ) -> dict[str, Any]:
        cutoff = _parse_iso(expires_before, "expires_before")
        now = _now()
        ids: list[str] = []
        for key in self.access.list_keys(tenant_id=tenant_id):
            if key.get("status") != "active":
                continue
            if issuer_id and key.get("issuer_key_id") != issuer_id:
                continue
            if source and key.get("source") != source:
                continue
            if cutoff and not (key.get("expires_at") and key["expires_at"] <= cutoff):
                continue
            if key.get("expires_at") and key["expires_at"] <= now:
                continue
            ids.append(key["id"])
        stamp = now_iso()
        if ids:
            placeholders = ",".join("?" for _ in ids)
            with self.store.tx() as connection:
                connection.execute(
                    f"UPDATE gateway_keys SET status = 'revoked', revoked_at = ?, updated_at = ?"
                    f" WHERE id IN ({placeholders}) AND status = 'active'",
                    [stamp, stamp, *ids],
                )
        self.store.audit(
            self.billing, tenant_id, "key.bulk_revoked",
            actor_type=actor_type, actor_member_id=actor_member_id, actor_label=actor_label,
            result="ok", reason=reason, details={"count": len(ids), "ids": ids[:50]},
        )
        return {"revoked": len(ids), "ids": ids}

    def revoke_tenant_short_keys(self, tenant_id: str, *, actor_type: str = "system",
                                 actor_member_id: str | None = None, actor_label: str | None = None) -> int:
        ids: list[str] = []
        for key in self.access.list_keys(tenant_id=tenant_id):
            if key.get("status") == "active" and key.get("expires_at"):
                ids.append(key["id"])
        stamp = now_iso()
        if ids:
            placeholders = ",".join("?" for _ in ids)
            with self.store.tx() as connection:
                connection.execute(
                    f"UPDATE gateway_keys SET status = 'revoked', revoked_at = ?, updated_at = ?"
                    f" WHERE id IN ({placeholders}) AND status = 'active'",
                    [stamp, stamp, *ids],
                )
        self.store.audit(
            self.billing, tenant_id, "key.bulk_revoked",
            actor_type=actor_type, actor_member_id=actor_member_id, actor_label=actor_label,
            reason="tenant_suspended", details={"count": len(ids)},
        )
        return len(ids)

    def expire_and_notify(self, notifier=None, *, now: datetime.datetime | None = None) -> dict[str, int]:
        current = (now or _now_dt()).replace(microsecond=0)
        current_iso = current.isoformat()
        threshold = int(self.store.config()["short_key_expiry_notice_seconds"])
        horizon = (current + datetime.timedelta(seconds=threshold)).isoformat()
        expired_rows: list[dict[str, Any]] = []
        notified = 0
        with self.access._connect() as connection:
            rows = connection.execute(
                "SELECT id, tenant_id, expires_at FROM gateway_keys"
                " WHERE status = 'active' AND expires_at IS NOT NULL AND expires_at <= ?"
                " AND expired_at IS NULL",
                (current_iso,),
            ).fetchall()
            for row in rows:
                expired_rows.append(dict(row))
                connection.execute(
                    "UPDATE gateway_keys SET expired_at = ? WHERE id = ?", (current_iso, row["id"])
                )
            expiring = connection.execute(
                "SELECT id, tenant_id, name, expires_at FROM gateway_keys"
                " WHERE status = 'active' AND expires_at IS NOT NULL AND expires_at > ? AND expires_at <= ?",
                (current_iso, horizon),
            ).fetchall()
            for row in expiring:
                existing = connection.execute(
                    "SELECT 1 FROM key_expiry_notices WHERE key_id = ? AND threshold_seconds = ?",
                    (row["id"], threshold),
                ).fetchone()
                if existing is not None:
                    continue
                connection.execute(
                    "INSERT INTO key_expiry_notices (key_id, threshold_seconds, notified_at)"
                    " VALUES (?, ?, ?)",
                    (row["id"], threshold, current_iso),
                )
                notified += 1
                try:
                    connection.execute(
                        "INSERT INTO alert_events"
                        " (id, tenant_id, rule_kind, threshold_micros, current_micros, channel, status, created_at)"
                        " VALUES (?, ?, 'key_expiring', ?, ?, 'inbox', 'recorded', ?)",
                        (uuid.uuid4().hex, row["tenant_id"], threshold, 0, current_iso),
                    )
                except Exception:  # noqa: BLE001, S110 - alert table optional in some setups
                    pass
                if notifier is not None:
                    try:
                        notifier("短时 Key 即将过期", f"Key {row['name']} 将于 {row['expires_at']} 过期")
                    except Exception:  # noqa: BLE001, S110
                        pass
            connection.commit()
        for row in expired_rows:
            self.store.audit(
                self.billing, row["tenant_id"], "key.expired",
                actor_type="system", target_type="key", target_id=row["id"],
                reason="expired", details={"expires_at": row["expires_at"]},
            )
        return {"expired": len(expired_rows), "notified": notified}
