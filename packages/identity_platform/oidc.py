"""OIDC SSO login, login policy and session recheck (018 US1)."""

from __future__ import annotations

import datetime
import time
from typing import Any
from urllib.parse import urlencode

import httpx
from billing_platform.auth import BillingError

from identity_platform.identities import (
    AUTO_ROLES,
    ROLE_ORDER,
    IdentityResolver,
    map_role,
)
from identity_platform.jwt import (
    JWKSCache,
    JWTError,
    generate_pkce_pair,
    random_token,
    verify_jwt,
)
from identity_platform.store import IdentityStore, now_iso

PROVISIONING_MODES = ("auto_create", "bind_only", "reject")
TOKEN_AUTH_METHODS = ("client_secret_basic", "client_secret_post", "none")
DEFAULT_ROLE_MAPPING: list[dict[str, Any]] = []


def _now_dt() -> datetime.datetime:
    return datetime.datetime.now(datetime.UTC).replace(microsecond=0)


def _validate_url(value: Any, field: str, allow_none: bool = False) -> str | None:
    if value is None or value == "":
        if allow_none:
            return None
        raise BillingError(f"{field} is required", status_code=400, code="invalid_oidc_config")
    from urllib.parse import urlparse

    parsed = urlparse(str(value))
    if parsed.scheme not in {"http", "https"} or not parsed.hostname:
        raise BillingError(f"{field} must be an http(s) URL", status_code=400, code="invalid_oidc_config")
    return str(value).strip()


class OIDCService:
    def __init__(
        self, store: IdentityStore, billing, jwks: JWKSCache, resolver: IdentityResolver,
        *, clock=time.time, http_transport: httpx.BaseTransport | None = None,
    ) -> None:
        self.store = store
        self.billing = billing
        self.jwks = jwks
        self.resolver = resolver
        self.clock = clock
        self.http_transport = http_transport

    def _client(self) -> httpx.Client:
        return httpx.Client(timeout=15, transport=self.http_transport)

    def _audit(self, tenant_id: str | None, action: str, *, actor_type: str = "member",
               actor_member_id: str | None = None, actor_label: str | None = None,
               target_type: str | None = None, target_id: str | None = None,
               result: str = "ok", reason: str | None = None, client_ip: str | None = None,
               details: dict[str, Any] | None = None) -> None:
        self.store.audit(
            self.billing, tenant_id, action, actor_type=actor_type, actor_member_id=actor_member_id,
            actor_label=actor_label, target_type=target_type, target_id=target_id,
            result=result, reason=reason, client_ip=client_ip, details=details,
        )

    # ---- config --------------------------------------------------------
    def get_config(self, tenant_id: str) -> dict[str, Any]:
        provider = self.store.get_provider_by_tenant(tenant_id)
        if provider is None:
            return {"tenant_id": tenant_id, "enabled": False, "provider": None}
        public = {
            key: provider.get(key) for key in (
                "id", "name", "issuer", "client_id", "client_secret_set", "token_auth_method",
                "scopes", "redirect_uri", "jwks_uri", "authorization_endpoint", "token_endpoint",
                "userinfo_endpoint", "subject_claim", "email_claim", "username_claim", "role_claim",
                "role_mapping", "max_auto_role", "default_role", "provisioning_mode", "enabled",
            )
        }
        return {"tenant_id": tenant_id, "enabled": bool(provider["enabled"]), "provider": public}

    def update_config(
        self, tenant_id: str, data: dict[str, Any], *,
        actor_type: str = "member", actor_member_id: str | None = None,
        actor_label: str | None = None, client_ip: str | None = None,
    ) -> dict[str, Any]:
        existing = self.store.get_provider_raw(
            (self.store.get_provider_by_tenant(tenant_id) or {}).get("id", "")
        ) if self.store.get_provider_by_tenant(tenant_id) else None
        name = str(data.get("name") or "").strip()
        if not name or len(name) > 80:
            raise BillingError("provider name must be 1-80 characters", status_code=400, code="invalid_oidc_config")
        issuer = str(_validate_url(data.get("issuer"), "issuer") or "").rstrip("/")
        client_id = str(data.get("client_id") or "").strip()
        if not client_id or len(client_id) > 200:
            raise BillingError("client_id is required", status_code=400, code="invalid_oidc_config")
        redirect_uri = str(_validate_url(data.get("redirect_uri"), "redirect_uri") or "")
        method = str(data.get("token_auth_method") or "client_secret_basic")
        if method not in TOKEN_AUTH_METHODS:
            raise BillingError("invalid token_auth_method", status_code=400, code="invalid_oidc_config")
        clear_secret = bool(data.get("clear_client_secret"))
        incoming_secret = data.get("client_secret")
        effective_secret = None if clear_secret else (
            incoming_secret if incoming_secret else (existing or {}).get("client_secret")
        )
        if method == "none" and effective_secret:
            raise BillingError(
                "token_auth_method=none requires an empty client_secret",
                status_code=400, code="invalid_oidc_config",
            )
        scopes = str(data.get("scopes") or "openid profile email").strip()
        if "openid" not in scopes.split():
            raise BillingError("scopes must include openid", status_code=400, code="invalid_oidc_config")
        max_auto_role = str(data.get("max_auto_role") or "member")
        default_role = str(data.get("default_role") or "viewer")
        if max_auto_role not in AUTO_ROLES or default_role not in AUTO_ROLES:
            raise BillingError("roles must be viewer/member/billing/admin", status_code=400, code="invalid_oidc_config")
        if ROLE_ORDER[default_role] > ROLE_ORDER[max_auto_role]:
            raise BillingError("default_role must not exceed max_auto_role", status_code=400, code="invalid_oidc_config")
        role_mapping = data.get("role_mapping") or []
        if not isinstance(role_mapping, list):
            raise BillingError("role_mapping must be a list", status_code=400, code="invalid_oidc_config")
        for rule in role_mapping:
            if not isinstance(rule, dict) or not str(rule.get("claim") or "").strip():
                raise BillingError("each role_mapping rule needs claim", status_code=400, code="invalid_oidc_config")
            if rule.get("role") not in AUTO_ROLES:
                raise BillingError("role_mapping cannot grant owner or unknown roles", status_code=400, code="invalid_oidc_config")
            if rule.get("contains") is None and rule.get("equals") is None:
                raise BillingError("role_mapping rule needs contains or equals", status_code=400, code="invalid_oidc_config")
        mode = str(data.get("provisioning_mode") or "auto_create")
        if mode not in PROVISIONING_MODES:
            raise BillingError("invalid provisioning_mode", status_code=400, code="invalid_oidc_config")
        jwks_uri = _validate_url(data.get("jwks_uri"), "jwks_uri", allow_none=True)
        authorization_endpoint = _validate_url(data.get("authorization_endpoint"), "authorization_endpoint", allow_none=True)
        token_endpoint = _validate_url(data.get("token_endpoint"), "token_endpoint", allow_none=True)
        userinfo_endpoint = _validate_url(data.get("userinfo_endpoint"), "userinfo_endpoint", allow_none=True)
        claims = {}
        for field in ("subject_claim", "email_claim", "username_claim", "role_claim"):
            value = str(data.get(field) or {"subject_claim": "sub", "email_claim": "email",
                                            "username_claim": "preferred_username", "role_claim": "groups"}[field]).strip()
            if not value or len(value) > 100:
                raise BillingError(f"invalid {field}", status_code=400, code="invalid_oidc_config")
            claims[field] = value
        payload = {
            "name": name, "issuer": issuer, "client_id": client_id, "client_secret": incoming_secret,
            "clear_client_secret": clear_secret, "token_auth_method": method, "scopes": scopes,
            "redirect_uri": redirect_uri, "jwks_uri": jwks_uri,
            "authorization_endpoint": authorization_endpoint, "token_endpoint": token_endpoint,
            "userinfo_endpoint": userinfo_endpoint, "role_mapping": role_mapping,
            "max_auto_role": max_auto_role, "default_role": default_role,
            "provisioning_mode": mode, "enabled": bool(data.get("enabled", True)), **claims,
        }
        provider = self.store.upsert_provider(tenant_id, payload, actor_member_id)
        self._audit(
            tenant_id, "oidc.config.update", actor_type=actor_type, actor_member_id=actor_member_id,
            actor_label=actor_label, target_type="provider", target_id=provider.get("id"),
            client_ip=client_ip, details={"issuer": issuer, "client_id": client_id, "enabled": payload["enabled"]},
        )
        return self.get_config(tenant_id)

    # ---- login policy --------------------------------------------------
    def get_login_policy(self, tenant_id: str) -> dict[str, Any]:
        policy = self.store.get_login_policy(tenant_id)
        policy.pop("persisted", None)
        return policy

    def update_login_policy(
        self, tenant_id: str, data: dict[str, Any], *,
        actor_type: str = "member", actor_member_id: str | None = None,
        actor_label: str | None = None, client_ip: str | None = None,
    ) -> dict[str, Any]:
        existing = self.store.get_login_policy(tenant_id)
        recheck = int(data.get(
            "session_recheck_seconds",
            existing.get("session_recheck_seconds", self.store.config()["oidc_session_recheck_seconds"]),
        ))
        if recheck < 30 or recheck > 3600:
            raise BillingError("session_recheck_seconds must be 30-3600", status_code=400)
        ttl = data.get("session_ttl_seconds", existing.get("session_ttl_seconds"))
        if ttl is not None:
            ttl = int(ttl)
            if ttl < 60 or ttl > 2592000:
                raise BillingError("session_ttl_seconds must be 60-2592000", status_code=400)
        policy = {
            "allow_local_password": bool(data.get("allow_local_password", existing.get("allow_local_password", True))),
            "allow_local_admin_fallback": bool(
                data.get("allow_local_admin_fallback", existing.get("allow_local_admin_fallback", True))
            ),
            "enforce_sso": bool(data.get("enforce_sso", existing.get("enforce_sso", False))),
            "session_recheck_seconds": recheck,
            "session_ttl_seconds": ttl,
            "recheck_strict": bool(data.get("recheck_strict", existing.get("recheck_strict", False))),
        }
        updated = self.store.upsert_login_policy(tenant_id, policy, actor_member_id)
        self._audit(
            tenant_id, "oidc.policy.update", actor_type=actor_type, actor_member_id=actor_member_id,
            actor_label=actor_label, target_type="provider", client_ip=client_ip, details=policy,
        )
        updated.pop("persisted", None)
        return updated

    # ---- login flow ----------------------------------------------------
    def public_status(self, tenant_id: str) -> dict[str, Any]:
        provider = self.store.get_provider_by_tenant(tenant_id)
        if provider is None or not provider["enabled"]:
            return {"enabled": False, "provider_name": None, "start_url": "/api/identity/oidc/start"}
        return {"enabled": True, "provider_name": provider["name"], "start_url": "/api/identity/oidc/start"}

    def start_login(self, tenant_id: str, *, return_to: str = "/billing") -> dict[str, Any]:
        provider = self.store.get_provider_by_tenant(tenant_id)
        if provider is None or not provider["enabled"]:
            raise BillingError("OIDC is not configured or enabled", status_code=400, code="oidc_not_configured")
        raw = self.store.get_provider_raw(provider["id"])
        assert raw is not None
        try:
            endpoints = self.jwks.endpoints(raw)
        except JWTError as error:
            raise BillingError("identity provider unreachable", status_code=502, code="oidc_unreachable") from error
        state = random_token(32)
        nonce = random_token(32)
        verifier, challenge = generate_pkce_pair()
        now = _now_dt()
        expires = (now + datetime.timedelta(minutes=10)).isoformat()
        safe_return = return_to if isinstance(return_to, str) and return_to.startswith("/") and not return_to.startswith("//") else "/billing"
        self.store.create_transaction(
            state=state, tenant_id=tenant_id, provider_id=provider["id"], nonce=nonce,
            code_verifier=verifier, redirect_uri=provider["redirect_uri"], created_at=now.isoformat(),
            expires_at=expires, return_to=safe_return,
        )
        params = {
            "client_id": provider["client_id"],
            "redirect_uri": provider["redirect_uri"],
            "response_type": "code",
            "scope": provider["scopes"],
            "state": state,
            "nonce": nonce,
            "code_challenge": challenge,
            "code_challenge_method": "S256",
        }
        url = str(endpoints["authorization_endpoint"])
        separator = "&" if "?" in url else "?"
        return {
            "authorization_url": f"{url}{separator}{urlencode(params)}",
            "state": state, "expires_at": expires,
        }

    def callback(self, *, code: str | None, state: str | None, error: str | None = None,
                 error_description: str | None = None, client_ip: str | None = None) -> dict[str, Any]:
        if not state:
            raise BillingError("missing state", status_code=400, code="invalid_state")
        tx = self.store.get_transaction(state)
        if tx is None:
            raise BillingError("invalid state", status_code=400, code="invalid_state")
        tenant_id = tx["tenant_id"]
        now = _now_dt()
        if tx.get("expires_at") and datetime.datetime.fromisoformat(tx["expires_at"]) <= now:
            self._audit(tenant_id, "login.denied", actor_type="oidc", result="denied", reason="state_expired", client_ip=client_ip)
            raise BillingError("login state expired", status_code=400, code="invalid_state")
        if not self.store.consume_transaction(state):
            self._audit(tenant_id, "login.denied", actor_type="oidc", result="denied", reason="state_replayed", client_ip=client_ip)
            raise BillingError("login state already used", status_code=400, code="invalid_state")
        if error:
            self._audit(tenant_id, "login.denied", actor_type="oidc", result="denied",
                        reason=(error or "access_denied")[:100], client_ip=client_ip)
            raise BillingError("login cancelled by identity provider", status_code=401, code="login_cancelled")
        if not code:
            self._audit(tenant_id, "login.denied", actor_type="oidc", result="denied", reason="missing_code", client_ip=client_ip)
            raise BillingError("missing authorization code", status_code=400, code="invalid_request")
        provider = self.store.get_provider_by_tenant(tenant_id)
        if provider is None or not provider["enabled"]:
            raise BillingError("OIDC is not configured", status_code=400, code="oidc_not_configured")
        raw = self.store.get_provider_raw(provider["id"])
        assert raw is not None
        try:
            endpoints = self.jwks.endpoints(raw)
        except JWTError as jwt_error:
            self._audit(tenant_id, "login.denied", actor_type="oidc", result="failed", reason="idp_unreachable", client_ip=client_ip)
            raise BillingError("identity provider unreachable", status_code=502, code="oidc_unreachable") from jwt_error
        config = self.store.config()
        token_payload: dict[str, Any] = {
            "grant_type": "authorization_code",
            "code": code,
            "redirect_uri": tx["redirect_uri"],
            "code_verifier": tx["code_verifier"],
        }
        method = provider.get("token_auth_method") or "client_secret_basic"
        headers = {"Accept": "application/json"}
        auth = None
        secret = raw.get("client_secret")
        if method == "client_secret_basic" and secret:
            auth = (raw["client_id"], secret)
        elif method == "client_secret_post" and secret:
            token_payload["client_id"] = raw["client_id"]
            token_payload["client_secret"] = secret
        elif method != "none":
            token_payload["client_id"] = raw["client_id"]
        try:
            with self._client() as client:
                response = client.post(str(endpoints["token_endpoint"]), data=token_payload, headers=headers, auth=auth)
            if response.status_code >= 400:
                raise BillingError("identity provider rejected token exchange", status_code=401, code="token_exchange_failed")
            tokens = response.json()
        except BillingError:
            self._audit(tenant_id, "login.denied", actor_type="oidc", result="failed", reason="token_exchange_failed", client_ip=client_ip)
            raise
        except Exception as idp_error:
            self._audit(tenant_id, "login.denied", actor_type="oidc", result="failed", reason="idp_unreachable", client_ip=client_ip)
            raise BillingError(f"identity provider unreachable: {idp_error}", status_code=401, code="idp_unreachable") from idp_error
        id_token = tokens.get("id_token")
        if not id_token:
            self._audit(tenant_id, "login.denied", actor_type="oidc", result="failed", reason="missing_id_token", client_ip=client_ip)
            raise BillingError("identity provider did not return an id_token", status_code=401, code="invalid_token")
        try:
            claims = verify_jwt(
                id_token,
                expected_issuer=str(raw["issuer"]),
                client_id=str(raw["client_id"]),
                jwks_cache=self.jwks,
                jwks_uri=endpoints.get("jwks_uri"),
                clock_skew=int(config["oidc_clock_skew_seconds"]),
                nonce=tx["nonce"],
                now=self.clock(),
            )
        except JWTError as jwt_error:
            self.store.update_provider_health(raw["id"], last_verify_error_at=now_iso(), last_error=jwt_error.message[:200])
            self._audit(tenant_id, "login.denied", actor_type="oidc", result="failed", reason=jwt_error.code, client_ip=client_ip)
            raise BillingError(jwt_error.message, status_code=401, code=jwt_error.code) from jwt_error
        self.store.update_provider_health(raw["id"], last_verify_ok_at=now_iso())
        identity, member, _role = self.resolver.resolve(
            provider, claims, actor_label=f"oidc:{str(claims.get('sub') or '')[:24]}", client_ip=client_ip,
        )
        session = self.billing.auth.issue_session_for_member(
            member["id"], identity_id=identity["id"], access_token=tokens.get("access_token"),
            actor_type="oidc",
        )
        return {"session": session, "return_to": tx.get("return_to") or "/billing"}

    # ---- session recheck ----------------------------------------------
    def recheck_session(self, member: dict[str, Any], session: dict[str, Any], force: bool) -> tuple[bool, str | None]:
        identity = self.store.get_identity(member["tenant_id"], session.get("identity_id") or "")
        if identity is None or identity.get("status") != "active":
            return False, None
        policy = self.store.get_login_policy(member["tenant_id"])
        interval = int(policy.get("session_recheck_seconds") or self.store.config()["oidc_session_recheck_seconds"])
        now = self.clock()
        last = session.get("last_recheck_at")
        last_ts = None
        if last:
            try:
                last_ts = datetime.datetime.fromisoformat(last).timestamp()
            except ValueError:
                last_ts = None
        if not force and last_ts is not None and now - last_ts < interval:
            return True, None
        provider = self.store.get_provider_by_tenant(member["tenant_id"])
        access_token = session.get("oidc_access_token")
        if provider is None or not access_token:
            self.store.touch_identity(identity["id"], role_check=True)
            return True, None
        raw = self.store.get_provider_raw(provider["id"])
        assert raw is not None
        endpoints = self.jwks.endpoints(raw)
        userinfo_url = endpoints.get("userinfo_endpoint")
        if not userinfo_url:
            self.store.touch_identity(identity["id"], role_check=True)
            return True, None
        strict = bool(policy.get("recheck_strict"))
        try:
            with self._client() as client:
                response = client.get(userinfo_url, headers={"Authorization": f"Bearer {access_token}"})
        except Exception:  # noqa: BLE001
            self._audit(member["tenant_id"], "login.denied", actor_type="oidc", result="failed", reason="idp_unreachable")
            if strict:
                raise BillingError("identity provider recheck failed", status_code=503, code="recheck_failed")
            return True, None
        if response.status_code in {401, 403, 404}:
            self._audit(member["tenant_id"], "login.denied", actor_type="oidc", actor_member_id=member["id"],
                        result="denied", reason="session_revoked")
            return False, None
        if response.status_code >= 400:
            self._audit(member["tenant_id"], "login.denied", actor_type="oidc", result="failed", reason=f"recheck_{response.status_code}")
            if strict:
                raise BillingError("identity provider recheck failed", status_code=503, code="recheck_failed")
            return True, None
        try:
            claims = response.json()
        except Exception:  # noqa: BLE001
            if strict:
                raise BillingError("identity provider recheck returned invalid payload", status_code=503, code="recheck_failed")
            return True, None
        if not isinstance(claims, dict):
            return True, None
        subject_claim = provider.get("subject_claim") or "sub"
        from identity_platform.identities import claim_value

        current_sub = claim_value(claims, subject_claim)
        if current_sub is not None and str(current_sub) != identity["subject"]:
            self._audit(member["tenant_id"], "login.denied", actor_type="oidc", actor_member_id=member["id"],
                        result="denied", reason="subject_mismatch")
            return False, None
        email = claim_value(claims, provider.get("email_claim") or "email")
        self.store.touch_identity(identity["id"], role_check=True, email=str(email)[:200] if email else None)
        new_role = None
        if any(claim_value(claims, str((rule or {}).get("claim") or provider.get("role_claim") or "groups")) is not None
               for rule in (provider.get("role_mapping") or [])) or provider.get("role_mapping"):
            mapped = map_role(provider, claims)
            if mapped != member["role"]:
                new_role = mapped
                self._audit(
                    member["tenant_id"], "oidc.role_updated",
                    actor_type="oidc", actor_member_id=member["id"],
                    target_type="member", target_id=member["id"], reason="recheck_role_change",
                    details={"old_role": member["role"], "new_role": mapped},
                )
        return True, new_role
