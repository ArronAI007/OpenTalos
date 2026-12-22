"""IdentityService facade: wiring, config, health and scheduling (018)."""

from __future__ import annotations

import datetime
import time
from pathlib import Path
from typing import Any

from billing_platform.auth import BillingError
from billing_platform.service import BillingService
from gateway_access.store import GatewayAccessStore

from identity_platform.exchange import TokenExchangeService
from identity_platform.identities import IdentityResolver
from identity_platform.issuers import IssuerService
from identity_platform.jwt import JWKSCache
from identity_platform.oidc import OIDCService
from identity_platform.store import DEFAULT_CONFIG, IdentityStore, now_iso


class IdentityService:
    def __init__(
        self,
        path: Path | str,
        *,
        billing: BillingService | None = None,
        access_store: GatewayAccessStore | None = None,
        http_transport=None,
        notifier=None,
        clock=time.monotonic,
    ) -> None:
        self.billing = billing or BillingService(path)
        self.access = access_store or GatewayAccessStore(path)
        self.store = IdentityStore(path)
        self.notifier = notifier
        config = self.store.config()
        self.jwks = JWKSCache(
            transport=http_transport,
            clock=clock,
            cache_ttl=int(config.get("jwks_cache_ttl_seconds") or 3600),
        )
        self.resolver = IdentityResolver(self.store, self.billing)
        self.issuers = IssuerService(self.store, self.billing, self.access)
        self.oidc = OIDCService(
            self.store, self.billing, self.jwks, self.resolver,
            http_transport=http_transport, clock=time.time,
        )
        self.exchange = TokenExchangeService(self.store, self.billing, self.issuers, self.jwks)
        self.billing.auth.session_rechecker = self.oidc.recheck_session

    def audit(self, tenant_id: str | None, action: str, **kwargs: Any) -> None:
        self.store.audit(self.billing, tenant_id, action, **kwargs)

    # ---- platform config ----------------------------------------------
    def get_config(self) -> dict[str, Any]:
        return self.store.config()

    def update_config(self, data: dict[str, Any], *, actor_type: str = "member",
                      actor_member_id: str | None = None, actor_label: str | None = None,
                      client_ip: str | None = None) -> dict[str, Any]:
        updates: dict[str, Any] = {}
        for key, value in data.items():
            if key not in DEFAULT_CONFIG:
                raise BillingError(f"unknown identity config: {key}", status_code=400)
            if key in {"local_admin_fallback_enabled", "token_exchange_require_jti",
                       "short_key_allow_admin_scopes", "short_key_expires_inflight"}:
                updates[key] = bool(value)
            else:
                if value is None or not isinstance(value, (int, float)) or int(value) < 0:
                    raise BillingError(f"{key} must be a non-negative integer", status_code=400)
                updates[key] = int(value)
        merged = {**self.store.config(), **updates}
        if merged["short_key_default_ttl_seconds"] > merged["short_key_max_ttl_seconds"]:
            raise BillingError("short_key_default_ttl_seconds must not exceed max", status_code=400)
        if merged["short_key_max_ttl_seconds"] > 86400 or merged["short_key_max_ttl_seconds"] < 60:
            raise BillingError("short_key_max_ttl_seconds must be 60-86400", status_code=400)
        if merged["oidc_session_recheck_seconds"] < 30 or merged["oidc_session_recheck_seconds"] > 3600:
            raise BillingError("oidc_session_recheck_seconds must be 30-3600", status_code=400)
        for key, value in updates.items():
            self.store.set_config(key, value)
        self.audit(
            None, "identity.config.update", actor_type=actor_type, actor_member_id=actor_member_id,
            actor_label=actor_label, client_ip=client_ip, details=updates,
        )
        return self.store.config()

    # ---- health & schedule --------------------------------------------
    def health_summary(self) -> dict[str, Any]:
        try:
            with self.store._connect() as connection:
                providers = connection.execute(
                    "SELECT COUNT(*) FROM oidc_providers WHERE enabled = 1"
                ).fetchone()[0]
                health = connection.execute(
                    "SELECT MAX(jwks_fetched_at) AS last_refresh,"
                    " (SELECT last_error FROM oidc_provider_health WHERE last_error IS NOT NULL"
                    "  ORDER BY last_verify_error_at DESC LIMIT 1) AS last_error"
                    " FROM oidc_provider_health"
                ).fetchone()
                issuers = connection.execute(
                    "SELECT COUNT(*) FROM issuer_keys WHERE status = 'active'"
                ).fetchone()[0]
            now = now_iso()
            keys = list(self.access.list_keys())
            active_short = sum(
                1 for key in keys
                if key.get("source") in {"issuer", "oidc"} and key.get("status") == "active"
                and (not key.get("expires_at") or key["expires_at"] > now)
            )
            expiring = sum(
                1 for key in keys
                if key.get("status") == "active" and key.get("expires_at") and key["expires_at"] > now
                and self._seconds_until(key["expires_at"]) <= int(self.store.config()["short_key_expiry_notice_seconds"])
            )
            return {
                "oidc_providers_enabled": int(providers),
                "last_jwks_refresh_at": health["last_refresh"] if health else None,
                "last_error": (health["last_error"] if health else None),
                "issuer_keys_active": int(issuers),
                "short_keys_active": active_short,
                "short_keys_expiring": expiring,
            }
        except Exception as error:  # noqa: BLE001 - health must degrade, never crash
            return {"degraded": True, "error": str(error)[:200]}

    @staticmethod
    def _seconds_until(iso: str) -> float:
        try:
            target = datetime.datetime.fromisoformat(iso)
        except ValueError:
            return 0.0
        return (target - datetime.datetime.now(datetime.UTC)).total_seconds()

    def check_schedule(self, *, now: datetime.datetime | None = None) -> dict[str, Any]:
        result = self.issuers.expire_and_notify(self.notifier, now=now)
        current = (now or datetime.datetime.now(datetime.UTC)).replace(microsecond=0).isoformat()
        try:
            with self.store.tx() as connection:
                connection.execute("DELETE FROM jti_replays WHERE expires_at <= ?", (current,))
                connection.execute(
                    "DELETE FROM oidc_login_transactions WHERE expires_at <= ?", (current,)
                )
        except Exception:  # noqa: BLE001, S110
            pass
        return result


def health_for_db(path) -> dict[str, Any]:
    """Lightweight identity summary for /healthz without creating tables."""
    from storage.sqlite import connect

    try:
        with connect(path) as connection:
            tables = {
                row["name"] for row in connection.execute("SELECT name FROM sqlite_master WHERE type='table'")
            }
            if "oidc_providers" not in tables:
                return {"degraded": False, "oidc_providers_enabled": 0, "issuer_keys_active": 0,
                        "short_keys_active": 0, "short_keys_expiring": 0, "last_jwks_refresh_at": None, "last_error": None}
            providers = connection.execute(
                "SELECT COUNT(*) FROM oidc_providers WHERE enabled = 1"
            ).fetchone()[0]
            health = connection.execute(
                "SELECT MAX(jwks_fetched_at) AS last_refresh,"
                " (SELECT last_error FROM oidc_provider_health WHERE last_error IS NOT NULL"
                "  ORDER BY last_verify_error_at DESC LIMIT 1) AS last_error FROM oidc_provider_health"
            ).fetchone()
            issuers = connection.execute(
                "SELECT COUNT(*) FROM issuer_keys WHERE status = 'active'"
            ).fetchone()[0]
            now = now_iso()
            keys = connection.execute(
                "SELECT source, status, expires_at FROM gateway_keys WHERE source IN ('issuer','oidc')"
            ).fetchall()
            active = sum(
                1 for key in keys
                if key["status"] == "active" and (not key["expires_at"] or key["expires_at"] > now)
            )
            expiring = sum(
                1 for key in keys
                if key["status"] == "active" and key["expires_at"] and key["expires_at"] > now
                and IdentityService._seconds_until(key["expires_at"]) <= 3600
            )
            return {
                "degraded": False, "oidc_providers_enabled": int(providers),
                "last_jwks_refresh_at": health["last_refresh"], "last_error": health["last_error"],
                "issuer_keys_active": int(issuers), "short_keys_active": active, "short_keys_expiring": expiring,
            }
    except Exception as error:  # noqa: BLE001
        return {"degraded": True, "error": str(error)[:200]}
