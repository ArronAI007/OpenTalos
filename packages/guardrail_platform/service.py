"""GuardrailService facade: evaluation, provider orchestration, events, test and config (020)."""

from __future__ import annotations

import datetime
import re
import time
import uuid
from pathlib import Path
from typing import Any

from agent_platform.secrets import AgentSecretVault

from guardrail_platform import engine
from guardrail_platform.bounds import (
    CATEGORIES,
    EVENT_ACTIONS,
    EVENT_STAGES,
    PRIVACY_PREVIEW_PREFIX,
    PROVIDER_TYPES,
)
from guardrail_platform.errors import GuardrailError
from guardrail_platform.policies import PolicyService
from guardrail_platform.provider import (
    ModerationProviderClient,
    ProviderError,
    validate_public_url,
)
from guardrail_platform.store import GuardrailStore
from guardrail_platform.streaming import GuardrailStreamState

_EVENT_COLUMNS = (
    "id", "request_id", "tenant_id", "key_id", "model", "policy_id", "rule_id",
    "category", "action", "stage", "source", "result", "provider_name",
    "provider_latency_ms", "match_count", "error_code", "http_status", "created_at",
)


def _invalid(code: str, detail: str, status: int = 400) -> GuardrailError:
    return GuardrailError(code, detail, status_code=status)


def _parse_time(value: str | None) -> str | None:
    if not value:
        return None
    try:
        parsed = datetime.datetime.fromisoformat(str(value).strip())
    except ValueError as error:
        raise _invalid("invalid_guardrail_filter", "invalid ISO time filter") from error
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=datetime.UTC)
    return parsed.astimezone(datetime.UTC).replace(microsecond=0).isoformat()


def _stage_active(configured: str, stage: str) -> bool:
    return configured == "both" or configured == stage


class GuardrailService:
    def __init__(
        self,
        path: Path | str,
        *,
        billing,
        privacy_store=None,
        privacy_engine=None,
        plugin_store=None,
        clock=None,
        provider_transport=None,
        url_resolver=None,
        plugin_loader=None,
        vault_key_path: Path | str | None = None,
        response_max_bytes: int = 65536,
    ) -> None:
        self.path = Path(path)
        self.billing = billing
        self.privacy_store = privacy_store
        self.privacy_engine = privacy_engine
        self.plugin_store = plugin_store
        self.store = GuardrailStore(self.path, clock=clock)
        vault_path = Path(vault_key_path) if vault_key_path else self.path.with_name(
            f"{self.path.name}.guardrail-secrets.key"
        )
        self.vault = AgentSecretVault(vault_path)
        if plugin_loader is None and plugin_store is not None:
            plugin_loader = self._default_plugin_loader
        self.provider_client = ModerationProviderClient(
            transport=provider_transport, resolver=url_resolver, vault=self.vault,
            plugin_loader=plugin_loader, response_max_bytes=response_max_bytes,
        )
        self.policies = PolicyService(
            self.store, billing, url_validator=self._validate_url,
            plugin_validator=self._validate_plugin, vault=self.vault,
        )
        hooks = getattr(billing.auth, "tenant_created_hooks", None)
        if isinstance(hooks, list):
            hooks.append(self._on_tenant_created)

    # ---- provider/plugin validators ------------------------------------
    def _validate_url(self, url: str) -> str:
        try:
            return validate_public_url(url, self.provider_client.resolver)
        except ProviderError as error:
            raise _invalid("invalid_guardrail_provider", str(error)) from error

    def _validate_plugin(self, plugin_id: str) -> bool:
        if not isinstance(plugin_id, str) or not plugin_id.strip():
            raise _invalid("invalid_guardrail_provider", "plugin_id is required for plugin provider")
        if self.plugin_store is None:
            raise _invalid("invalid_guardrail_provider", "plugin store unavailable")
        try:
            record = self.plugin_store.get_plugin(plugin_id)
            if not record.get("enabled"):
                raise _invalid("invalid_guardrail_provider", "plugin is not enabled")
            self.plugin_store.verify(plugin_id)
        except Exception as error:
            if isinstance(error, GuardrailError):
                raise
            raise _invalid("invalid_guardrail_provider", "plugin not found or integrity check failed") from error
        return True

    def _default_plugin_loader(self, plugin_id: str):
        if self.plugin_store is None:
            return None
        from plugin_platform.provider import PluginCommandRunner

        record = self.plugin_store.get_plugin(plugin_id)
        if not record.get("enabled"):
            return None
        self.plugin_store.verify(plugin_id)
        runner = PluginCommandRunner(self.plugin_store.root / plugin_id, timeout_seconds=10.0)
        return record["manifest"], runner

    # ---- policy/template/config wrappers ------------------------------
    def list_policies(self, tenant_id: str):
        return self.policies.list_policies(tenant_id)

    def get_policy(self, policy_id: str, tenant_id: str):
        return self.policies.get_policy(policy_id, tenant_id)

    def create_policy(self, tenant_id: str, data, actor=None, *, client_ip=None):
        return self.policies.create_policy(tenant_id, data, actor, client_ip=client_ip)

    def update_policy(self, policy_id: str, tenant_id: str, data, actor=None, *, client_ip=None):
        return self.policies.update_policy(policy_id, tenant_id, data, actor, client_ip=client_ip)

    def delete_policy(self, policy_id: str, tenant_id: str, actor=None, *, client_ip=None):
        return self.policies.delete_policy(policy_id, tenant_id, actor, client_ip=client_ip)

    def list_rules(self, policy_id: str, tenant_id: str):
        return self.policies.list_rules(policy_id, tenant_id)

    def create_rule(self, policy_id: str, tenant_id: str, data, actor=None, *, client_ip=None):
        return self.policies.create_rule(policy_id, tenant_id, data, actor, client_ip=client_ip)

    def update_rule(self, rule_id: str, tenant_id: str, data, actor=None, *, client_ip=None):
        return self.policies.update_rule(rule_id, tenant_id, data, actor, client_ip=client_ip)

    def delete_rule(self, rule_id: str, tenant_id: str, actor=None, *, client_ip=None):
        return self.policies.delete_rule(rule_id, tenant_id, actor, client_ip=client_ip)

    def get_template(self):
        return self.policies.get_template()

    def replace_template(self, data, actor=None, *, client_ip=None):
        return self.policies.replace_template(data, actor, client_ip=client_ip)

    def delete_template(self, actor=None, *, client_ip=None):
        return self.policies.delete_template(actor, client_ip=client_ip)

    def apply_template(self, tenant_id: str, enabled: bool = False, actor=None, *, client_ip=None):
        return self.policies.apply_template(tenant_id, enabled=enabled, actor=actor, client_ip=client_ip)

    def config(self):
        return self.store.config()

    def update_config(self, data, actor=None, *, client_ip=None):
        return self.policies.update_config(data, actor, client_ip=client_ip)

    def _on_tenant_created(self, tenant_id: str, actor=None) -> None:
        self.policies.on_tenant_created(tenant_id, actor)

    # ---- provider config ----------------------------------------------
    def _provider_row(self, tenant_id: str) -> dict[str, Any] | None:
        with self.store._connect() as connection:
            row = connection.execute(
                "SELECT * FROM guardrail_provider_configs WHERE tenant_id = ?", (tenant_id,)
            ).fetchone()
        return dict(row) if row is not None else None

    @staticmethod
    def provider_public(row: dict[str, Any] | None, tenant_id: str) -> dict[str, Any]:
        if row is None:
            return {
                "tenant_id": tenant_id, "enabled": False, "provider_name": None,
                "provider_type": None, "endpoint": None, "plugin_id": None,
                "credential_set": False, "timeout_seconds": 5, "confidence_threshold": 0.5,
                "send_raw_content": False, "outbound_ack": False,
                "raw_ack_by_member_id": None, "raw_ack_at": None,
                "health_status": "unknown", "last_error": None, "last_checked_at": None,
                "created_at": None, "updated_at": None, "updated_by_member_id": None,
            }
        return {
            "tenant_id": row["tenant_id"], "enabled": bool(row["enabled"]),
            "provider_name": row["provider_name"], "provider_type": row["provider_type"],
            "endpoint": row["endpoint"], "plugin_id": row["plugin_id"],
            "credential_set": bool(row.get("credential_encrypted")),
            "timeout_seconds": int(row["timeout_seconds"]),
            "confidence_threshold": float(row["confidence_threshold"]),
            "send_raw_content": bool(row["send_raw_content"]),
            "outbound_ack": bool(row["outbound_ack"]),
            "raw_ack_by_member_id": row.get("raw_ack_by_member_id"),
            "raw_ack_at": row.get("raw_ack_at"),
            "health_status": row["health_status"], "last_error": row.get("last_error"),
            "last_checked_at": row.get("last_checked_at"),
            "created_at": row["created_at"], "updated_at": row["updated_at"],
            "updated_by_member_id": row.get("updated_by_member_id"),
        }

    def get_provider(self, tenant_id: str) -> dict[str, Any]:
        self.policies._tenant_exists(tenant_id)
        return self.provider_public(self._provider_row(tenant_id), tenant_id)

    def upsert_provider(self, tenant_id: str, data: dict[str, Any], actor=None, *, client_ip=None) -> dict[str, Any]:
        self.policies._tenant_exists(tenant_id)
        if not isinstance(data, dict):
            raise _invalid("invalid_guardrail_provider", "payload must be an object")
        config = self.store.config()
        if not config.get("external_provider_allowed"):
            raise GuardrailError("external_provider_disabled", "external provider is disabled by platform", status_code=403)
        allowed = {
            "enabled", "provider_name", "provider_type", "endpoint", "plugin_id",
            "credential", "clear_credential", "timeout_seconds", "confidence_threshold",
            "send_raw_content", "outbound_ack", "confirm_send_raw",
        }
        unknown = set(data) - allowed
        if unknown:
            raise _invalid("invalid_guardrail_provider", f"unknown provider fields: {sorted(unknown)}")
        existing = self._provider_row(tenant_id)
        info = self.policies._actor(actor)
        stamp = self.store.now_iso()

        def bool_field(name: str, default: bool) -> bool:
            if name in data:
                if not isinstance(data[name], bool):
                    raise _invalid("invalid_guardrail_provider", f"{name} must be boolean")
                return data[name]
            return bool(existing[name]) if existing and name in existing else default

        enabled = bool_field("enabled", False)
        outbound_ack = bool_field("outbound_ack", False)
        send_raw = bool_field("send_raw_content", False)
        clear_credential = bool_field("clear_credential", False)
        confirm_raw = bool_field("confirm_send_raw", False)
        provider_name = data.get("provider_name", existing["provider_name"] if existing else None)
        if not isinstance(provider_name, str) or not provider_name.strip() or len(provider_name.strip()) > 80:
            raise _invalid("invalid_guardrail_provider", "provider_name must be 1-80 characters")
        provider_name = provider_name.strip()
        provider_type = data.get("provider_type", existing["provider_type"] if existing else "http")
        if provider_type not in PROVIDER_TYPES:
            raise _invalid("invalid_guardrail_provider", "invalid provider_type")
        endpoint = data.get("endpoint", existing["endpoint"] if existing else None)
        plugin_id = data.get("plugin_id", existing["plugin_id"] if existing else None)
        if endpoint is not None and not isinstance(endpoint, str):
            raise _invalid("invalid_guardrail_provider", "endpoint must be a string or null")
        if plugin_id is not None and not isinstance(plugin_id, str):
            raise _invalid("invalid_guardrail_provider", "plugin_id must be a string or null")
        if provider_type == "http":
            if not endpoint:
                raise _invalid("invalid_guardrail_provider", "endpoint is required for http provider")
            endpoint = self._validate_url(endpoint)
            plugin_id = None
        else:
            if not plugin_id:
                raise _invalid("invalid_guardrail_provider", "plugin_id is required for plugin provider")
            self._validate_plugin(plugin_id)
            endpoint = None
        timeout = data.get("timeout_seconds", existing["timeout_seconds"] if existing else 5)
        max_timeout = int(config.get("external_timeout_max_seconds") or 10)
        if isinstance(timeout, bool) or not isinstance(timeout, int) or not 1 <= timeout <= max_timeout:
            raise _invalid("invalid_guardrail_provider", f"timeout_seconds must be 1..{max_timeout}")
        confidence = data.get(
            "confidence_threshold", existing["confidence_threshold"] if existing else 0.5
        )
        if isinstance(confidence, bool) or not isinstance(confidence, (int, float)) or not 0 <= float(confidence) <= 1:
            raise _invalid("invalid_guardrail_provider", "confidence_threshold must be 0..1")
        confidence = float(confidence)
        if enabled and not outbound_ack:
            raise _invalid("outbound_ack_required", "outbound_ack must be confirmed before enabling provider")
        existing_raw = bool(existing["send_raw_content"]) if existing else False
        raw_granted = False
        raw_revoked = False
        raw_ack_by = existing.get("raw_ack_by_member_id") if existing else None
        raw_ack_at = existing.get("raw_ack_at") if existing else None
        if send_raw:
            if not outbound_ack:
                raise _invalid("raw_consent_required", "outbound_ack is required for send_raw_content")
            if not existing_raw:
                if not confirm_raw:
                    raise _invalid("raw_consent_required", "send_raw_content requires explicit confirm_send_raw=true")
                raw_granted = True
                raw_ack_by = info["member_id"] or info["actor_label"] or "local"
                raw_ack_at = stamp
        elif existing_raw:
            raw_revoked = True
            raw_ack_by = None
            raw_ack_at = None
        encrypted = existing.get("credential_encrypted") if existing else None
        credential_changed = False
        if clear_credential:
            credential_changed = bool(encrypted)
            encrypted = None
        elif "credential" in data and data["credential"] not in (None, ""):
            credential = data["credential"]
            if not isinstance(credential, str) or len(credential) > 1000:
                raise _invalid("invalid_guardrail_provider", "credential must be 1-1000 characters")
            try:
                encrypted = self.provider_client.encrypt_credential(tenant_id, credential)
            except ProviderError as error:
                raise _invalid("invalid_guardrail_provider", "credential encryption failed") from error
            credential_changed = True
        with self.store.tx() as connection:
            connection.execute(
                "INSERT INTO guardrail_provider_configs (tenant_id, enabled, provider_name, provider_type,"
                " endpoint, plugin_id, credential_encrypted, timeout_seconds, confidence_threshold,"
                " send_raw_content, outbound_ack, raw_ack_by_member_id, raw_ack_at, health_status,"
                " last_error, last_checked_at, created_at, updated_at, updated_by_member_id)"
                " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)"
                " ON CONFLICT(tenant_id) DO UPDATE SET enabled = excluded.enabled,"
                " provider_name = excluded.provider_name, provider_type = excluded.provider_type,"
                " endpoint = excluded.endpoint, plugin_id = excluded.plugin_id,"
                " credential_encrypted = excluded.credential_encrypted,"
                " timeout_seconds = excluded.timeout_seconds,"
                " confidence_threshold = excluded.confidence_threshold,"
                " send_raw_content = excluded.send_raw_content, outbound_ack = excluded.outbound_ack,"
                " raw_ack_by_member_id = excluded.raw_ack_by_member_id, raw_ack_at = excluded.raw_ack_at,"
                " updated_at = excluded.updated_at, updated_by_member_id = excluded.updated_by_member_id",
                (
                    tenant_id, int(enabled), provider_name, provider_type, endpoint, plugin_id,
                    encrypted, int(timeout), confidence, int(send_raw), int(outbound_ack),
                    raw_ack_by, raw_ack_at,
                    existing["health_status"] if existing else "unknown",
                    existing.get("last_error") if existing else None,
                    existing.get("last_checked_at") if existing else None,
                    existing["created_at"] if existing else stamp, stamp, info["member_id"],
                ),
            )
        self.policies.audit(
            tenant_id, "guardrail.provider.updated", actor,
            {"provider_name": provider_name, "provider_type": provider_type, "enabled": enabled,
             "outbound_ack": outbound_ack, "send_raw_content": send_raw,
             "endpoint_configured": provider_type == "http", "plugin_id": plugin_id,
             "credential_changed": credential_changed},
            target_type="provider", target_id=tenant_id, client_ip=client_ip,
        )
        if raw_granted:
            self.policies.audit(
                tenant_id, "guardrail.provider.raw_consent_granted", actor,
                {"provider_name": provider_name}, target_type="provider", target_id=tenant_id,
                client_ip=client_ip,
            )
        if raw_revoked:
            self.policies.audit(
                tenant_id, "guardrail.provider.raw_consent_revoked", actor,
                {"provider_name": provider_name}, target_type="provider", target_id=tenant_id,
                client_ip=client_ip,
            )
        return self.get_provider(tenant_id)

    def delete_provider(self, tenant_id: str, actor=None, *, client_ip=None) -> dict[str, Any]:
        self.policies._tenant_exists(tenant_id)
        if self._provider_row(tenant_id) is None:
            raise GuardrailError("provider_not_found", "provider not configured", status_code=404)
        with self.store.tx() as connection:
            connection.execute("DELETE FROM guardrail_provider_configs WHERE tenant_id = ?", (tenant_id,))
        self.policies.audit(
            tenant_id, "guardrail.provider.updated", actor, {"deleted": True},
            target_type="provider", target_id=tenant_id, client_ip=client_ip,
        )
        return {"ok": True}

    def _update_health(self, tenant_id: str, status: str, last_error: str | None = None) -> None:
        try:
            with self.store.tx() as connection:
                connection.execute(
                    "UPDATE guardrail_provider_configs SET health_status = ?, last_error = ?,"
                    " last_checked_at = ? WHERE tenant_id = ?",
                    (status, (last_error or "")[:200] or None, self.store.now_iso(), tenant_id),
                )
        except Exception:  # noqa: BLE001, S110
            pass

    # ---- privacy preview (non-persistent) -----------------------------
    def privacy_preview_text(self, text: str) -> str:
        if self.privacy_store is None:
            return text
        try:
            settings = self.privacy_store.get_settings()
            if not settings.get("enabled"):
                return text
            rules = self.privacy_store.list_rules()
        except Exception:  # noqa: BLE001
            return text
        preview = text
        for rule in rules:
            if not getattr(rule, "enabled", True):
                continue
            try:
                preview = re.sub(
                    rule.pattern, f"{PRIVACY_PREVIEW_PREFIX}{rule.category}]", preview, flags=re.DOTALL
                )
            except re.error:
                continue
        return preview

    # ---- events --------------------------------------------------------
    def _insert_events(self, entries: list[dict[str, Any]]) -> None:
        if not entries:
            return
        stamp = self.store.now_iso()
        with self.store.tx() as connection:
            for entry in entries:
                connection.execute(
                    "INSERT INTO guardrail_events (id, request_id, tenant_id, key_id, model, policy_id,"
                    " rule_id, category, action, stage, source, result, provider_name, provider_latency_ms,"
                    " match_count, error_code, http_status, created_at)"
                    " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (
                        uuid.uuid4().hex, entry.get("request_id"), entry.get("tenant_id"),
                        entry.get("key_id"), entry.get("model"), entry.get("policy_id"),
                        entry.get("rule_id"), entry.get("category"), entry.get("action", "allow"),
                        entry.get("stage", "request"), entry.get("source", "local"),
                        entry.get("result", "allowed"), entry.get("provider_name"),
                        entry.get("provider_latency_ms"), int(entry.get("match_count") or 0),
                        entry.get("error_code"), entry.get("http_status"), stamp,
                    ),
                )

    def _hit_events(
        self, hits: list[dict[str, Any]], *, tenant_id, request_id, key_id, model, stage,
        provider_name=None, provider_latency_ms=None, http_status=None,
    ) -> list[dict[str, Any]]:
        entries = []
        for hit in hits:
            entries.append({
                "request_id": request_id, "tenant_id": tenant_id, "key_id": key_id,
                "model": model, "policy_id": hit.get("policy_id"), "rule_id": hit.get("rule_id"),
                "category": hit.get("category"), "action": hit.get("action", "warn"),
                "stage": stage, "source": hit.get("source", "local"),
                "result": "matched", "provider_name": provider_name if hit.get("source") == "external" else None,
                "provider_latency_ms": provider_latency_ms if hit.get("source") == "external" else None,
                "match_count": int(hit.get("match_count") or 1), "http_status": http_status,
            })
        return entries

    def _allow_event(self, *, tenant_id, request_id, key_id, model, stage) -> dict[str, Any]:
        return {
            "request_id": request_id, "tenant_id": tenant_id, "key_id": key_id, "model": model,
            "action": "allow", "stage": stage, "source": "local", "result": "allowed",
        }

    def _failure_events(
        self, *, tenant_id, request_id, key_id, model, stage, error_code, fail_mode,
        provider_name=None, latency=None, http_status=503,
    ) -> list[dict[str, Any]]:
        return [
            {
                "request_id": request_id, "tenant_id": tenant_id, "key_id": key_id, "model": model,
                "action": "warn" if fail_mode == "fail_open" else "block", "stage": "provider",
                "source": "external" if provider_name else "system", "result": "provider_error",
                "provider_name": provider_name, "provider_latency_ms": latency,
                "error_code": error_code, "http_status": None,
            },
            {
                "request_id": request_id, "tenant_id": tenant_id, "key_id": key_id, "model": model,
                "action": "warn" if fail_mode == "fail_open" else "block", "stage": stage,
                "source": "system", "result": "fail_open" if fail_mode == "fail_open" else "fail_closed",
                "error_code": error_code, "http_status": None if fail_mode == "fail_open" else http_status,
            },
        ]

    # ---- provider orchestration ---------------------------------------
    def _provider_context(
        self, tenant_id: str, policies: list[dict[str, Any]], *, stage: str, model: str | None
    ) -> dict[str, Any] | None:
        config = self.store.config()
        if not config.get("external_provider_allowed"):
            return None
        row = self._provider_row(tenant_id)
        if row is None or not row["enabled"] or not row["outbound_ack"]:
            return None
        provider_rules: list[tuple[dict[str, Any], dict[str, Any]]] = []
        fail_mode = None
        for policy in policies:
            if not _stage_active(str(policy.get("stage") or "both"), stage):
                continue
            if policy.get("scope_models") and (
                not model or not any(__import__("fnmatch").fnmatchcase(model, p) for p in policy["scope_models"])
            ):
                continue
            if not policy.get("use_external_provider", True):
                continue
            if fail_mode is None:
                fail_mode = policy.get("fail_mode") or "fail_closed"
            for rule in policy.get("rules") or []:
                if not rule.get("enabled", True) or rule.get("match_type") != "provider":
                    continue
                if not _stage_active(str(rule.get("stage") or "both"), stage):
                    continue
                provider_rules.append((policy, rule))
        if not provider_rules:
            return None
        return {
            "row": row, "config": config, "rules": provider_rules,
            "fail_mode": fail_mode or "fail_closed",
            "categories": sorted({rule["category"] for _p, rule in provider_rules}),
        }

    async def _call_provider(
        self, tenant_id: str, context: dict[str, Any], texts: list[str], *,
        request_id: str, stage: str, model: str | None, update_health: bool = True,
    ) -> dict[str, Any]:
        row = context["row"]
        config = context["config"]
        raw = bool(row["send_raw_content"])
        if raw:
            outbound_texts = list(texts)
        else:
            outbound_texts = [self.privacy_preview_text(text) for text in texts]
        payload = {
            "request_id": request_id, "tenant_id": tenant_id, "stage": stage,
            "model": model or "",
            "categories": context["categories"],
            "texts": [{"index": index, "text": text} for index, text in enumerate(outbound_texts)],
        }
        started = time.monotonic()
        try:
            result = await self.provider_client.moderate(
                row, payload, max_response_bytes=int(config.get("external_response_max_bytes") or 65536)
            )
            latency = int((time.monotonic() - started) * 1000)
            if update_health:
                self._update_health(tenant_id, "ok", None)
            return {"ok": True, "result": result, "latency": latency, "provider_name": row["provider_name"]}
        except ProviderError as error:
            latency = int((time.monotonic() - started) * 1000)
            if update_health:
                self._update_health(tenant_id, "error", error.code)
            return {"ok": False, "error": error, "latency": latency, "provider_name": row["provider_name"]}

    def _provider_hits(
        self, context: dict[str, Any], result: dict[str, Any]
    ) -> list[dict[str, Any]]:
        row = context["row"]
        global_threshold = float(row["confidence_threshold"])
        hits: list[dict[str, Any]] = []
        for item in result.get("results") or []:
            for cat in item.get("categories") or []:
                category = cat["category"]
                confidence = float(cat["confidence"])
                for policy, rule in context["rules"]:
                    if rule["category"] != category:
                        continue
                    threshold = max(global_threshold, float(rule.get("threshold") or 0))
                    if confidence < threshold:
                        continue
                    hits.append({
                        "policy_id": policy["id"], "rule_id": rule["id"],
                        "category": category, "action": rule["action"],
                        "match_type": "provider", "source": "external",
                        "match_count": 1,
                    })
        return hits

    @staticmethod
    def _applicable_policies(policies: list[dict[str, Any]], stage: str, model: str | None) -> list[dict[str, Any]]:
        import fnmatch

        result = []
        for policy in policies:
            if not _stage_active(str(policy.get("stage") or "both"), stage):
                continue
            scope = policy.get("scope_models") or []
            if scope and (not model or not any(fnmatch.fnmatchcase(model, p) for p in scope)):
                continue
            result.append(policy)
        return result

    @staticmethod
    def _aggregate_decision(hits: list[dict[str, Any]]) -> str:
        actions = {hit["action"] for hit in hits}
        if "block" in actions:
            return "block"
        if "redact" in actions:
            return "redact"
        if "warn" in actions:
            return "warn"
        return "allow"

    async def _evaluate_payload(
        self, tenant_id: str, payload: dict[str, Any], *, stage: str, model: str | None,
        request_id: str, key_id: str | None, record: bool = True,
    ) -> dict[str, Any]:
        policies = self._applicable_policies(
            self.policies.enabled_policies(tenant_id), stage, model
        )
        if not policies:
            return {"enabled": False, "decision": "allow", "hits": [], "warnings": [],
                    "payload": payload, "provider_used": False, "reason": None}
        config = self.store.config()
        max_scan = int(config.get("max_scan_chars") or 200000)
        try:
            local = engine.evaluate_payload(
                payload, policies, stage=stage, model=model, max_scan_chars=max_scan
            )
        except engine.EngineTooLarge:
            fail_mode = next(
                (p.get("fail_mode") or "fail_closed" for p in policies
                 if _stage_active(str(p.get("stage") or "both"), stage)),
                "fail_closed",
            )
            events = self._failure_events(
                tenant_id=tenant_id, request_id=request_id, key_id=key_id, model=model, stage=stage,
                error_code="input_too_large", fail_mode=fail_mode, http_status=503,
            ) if record else []
            if record:
                self._insert_events(events)
            if fail_mode == "fail_closed":
                return {"enabled": True, "decision": "unavailable", "hits": [], "warnings": [],
                        "payload": payload, "provider_used": False, "reason": "engine_unavailable"}
            return {"enabled": True, "decision": "allow", "hits": [], "warnings": [{"code": "guardrail_input_too_large"}],
                    "payload": payload, "provider_used": False, "reason": None}
        hits = list(local.hits)
        warnings = list(local.warnings)
        rewritten = local.payload
        provider_used = False
        reason = None
        latency = None
        provider_name = None
        context = self._provider_context(tenant_id, policies, stage=stage, model=model)
        if local.decision != "block" and context is not None:
            texts = engine.extract_texts(rewritten, stage)
            if texts:
                provider_used = True
                outcome = await self._call_provider(
                    tenant_id, context, texts, request_id=request_id, stage=stage, model=model
                )
                provider_name = outcome.get("provider_name")
                latency = outcome.get("latency")
                if outcome["ok"]:
                    phits = self._provider_hits(context, outcome["result"])
                    hits.extend(phits)
                    for hit in phits:
                        if hit["action"] == "warn":
                            warnings.append({
                                "policy_id": hit["policy_id"], "rule_id": hit["rule_id"],
                                "category": hit["category"], "action": "warn",
                            })
                else:
                    error = outcome["error"]
                    fail_mode = context["fail_mode"]
                    if record:
                        self._insert_events(self._failure_events(
                            tenant_id=tenant_id, request_id=request_id, key_id=key_id,
                            model=model, stage=stage, error_code=error.code, fail_mode=fail_mode,
                            provider_name=provider_name, latency=latency, http_status=503,
                        ))
                    if fail_mode == "fail_closed":
                        return {"enabled": True, "decision": "unavailable", "hits": hits,
                                "warnings": warnings, "payload": rewritten, "provider_used": True,
                                "reason": "provider_unavailable"}
                    warnings.append({"code": "guardrail_provider_unavailable"})
        decision = self._aggregate_decision(hits)
        if record:
            entries = self._hit_events(
                hits, tenant_id=tenant_id, request_id=request_id, key_id=key_id, model=model,
                stage=stage, provider_name=provider_name, provider_latency_ms=latency,
                http_status=451 if decision == "block" else None,
            )
            if not entries:
                entries = [self._allow_event(
                    tenant_id=tenant_id, request_id=request_id, key_id=key_id, model=model, stage=stage
                )]
            self._insert_events(entries)
        return {
            "enabled": True, "decision": decision, "hits": hits, "warnings": warnings,
            "payload": rewritten, "provider_used": provider_used, "reason": reason,
        }

    async def evaluate_request(
        self, tenant_id: str, payload: dict[str, Any], *, model: str | None,
        request_id: str, key_id: str | None = None,
    ) -> dict[str, Any]:
        return await self._evaluate_payload(
            tenant_id, payload, stage="request", model=model, request_id=request_id,
            key_id=key_id, record=True,
        )

    async def evaluate_response(
        self, tenant_id: str, payload: dict[str, Any], *, model: str | None,
        request_id: str, key_id: str | None = None,
    ) -> dict[str, Any]:
        return await self._evaluate_payload(
            tenant_id, payload, stage="response", model=model, request_id=request_id,
            key_id=key_id, record=True,
        )

    # ---- streaming -----------------------------------------------------
    def stream_snapshot(
        self, tenant_id: str, *, model: str | None = None, stage: str = "response"
    ) -> dict[str, Any] | None:
        policies = self._applicable_policies(
            self.policies.enabled_policies(tenant_id), stage, model
        )
        if not policies:
            return None
        config = self.store.config()
        window = int(config.get("stream_buffer_default_chars") or 512)
        for policy in policies:
            if policy.get("stream_buffer_chars"):
                window = int(policy["stream_buffer_chars"])
                break
        return {
            "tenant_id": tenant_id, "policies": policies, "config": config,
            "window_chars": max(64, min(4096, window)),
        }

    async def evaluate_stream_text(
        self, text: str, *, snapshot: dict[str, Any], stage: str, model: str | None,
        request_id: str = "",
    ) -> dict[str, Any]:
        policies = snapshot["policies"]
        config = snapshot["config"]
        max_scan = int(config.get("max_scan_chars") or 200000)
        try:
            local = engine.evaluate_text(
                text, policies, stage=stage, model=model, max_scan_chars=max_scan
            )
        except engine.EngineTooLarge:
            return {"decision": "unavailable", "reason": "engine_unavailable", "redacted_text": text,
                    "hits": [], "warnings": []}
        hits = list(local.hits)
        warnings = list(local.warnings)
        provider_used = False
        context = self._provider_context(snapshot["tenant_id"], policies, stage=stage, model=model)
        if local.decision != "block" and context is not None:
            outcome = await self._call_provider(
                snapshot["tenant_id"], context, [text], request_id=request_id,
                stage=stage, model=model, update_health=True,
            )
            provider_used = True
            if outcome["ok"]:
                phits = self._provider_hits(context, outcome["result"])
                hits.extend(phits)
                for hit in phits:
                    if hit["action"] == "warn":
                        warnings.append({
                            "policy_id": hit["policy_id"], "rule_id": hit["rule_id"],
                            "category": hit["category"], "action": "warn",
                        })
            else:
                if context["fail_mode"] == "fail_closed":
                    return {"decision": "unavailable", "reason": "provider_unavailable",
                            "redacted_text": text, "hits": hits, "warnings": warnings}
                warnings.append({"code": "guardrail_provider_unavailable"})
        decision = self._aggregate_decision(hits)
        return {
            "decision": decision, "redacted_text": local.redacted_text, "hits": hits,
            "warnings": warnings, "provider_used": provider_used,
        }

    def finalize_stream_events(
        self, state: GuardrailStreamState, *, tenant_id: str, request_id: str,
        key_id: str | None, model: str | None,
    ) -> None:
        entries: list[dict[str, Any]] = []
        if state.hits:
            entries.extend(self._hit_events(
                state.hits, tenant_id=tenant_id, request_id=request_id, key_id=key_id,
                model=model, stage="response", http_status=451 if state.blocked else None,
            ))
        if state.unavailable or (state.blocked and not state.hits):
            code = state.reason or ("provider_unavailable" if state.unavailable else "guardrail_blocked")
            entries.append({
                "request_id": request_id, "tenant_id": tenant_id, "key_id": key_id, "model": model,
                "action": "block", "stage": "response", "source": "system",
                "result": "fail_closed", "error_code": code, "http_status": 451 if state.blocked else 503,
                "match_count": 1,
            })
        if not entries:
            entries.append(self._allow_event(
                tenant_id=tenant_id, request_id=request_id, key_id=key_id, model=model, stage="response"
            ))
        self._insert_events(entries)

    # ---- test endpoint -------------------------------------------------
    async def test_evaluate(
        self, tenant_id: str, text: str, *, stage: str = "request", model: str | None = None,
        use_provider: bool = False,
    ) -> dict[str, Any]:
        self.policies._tenant_exists(tenant_id)
        config = self.store.config()
        max_scan = int(config.get("max_scan_chars") or 200000)
        if not isinstance(text, str) or not text or len(text) > max_scan:
            raise GuardrailError("guardrail_test_too_large", "test text exceeds max_scan_chars", status_code=400)
        policies = self.policies.enabled_policies(tenant_id)
        local = engine.evaluate_text(
            text, policies, stage=stage, model=model, max_scan_chars=max_scan
        )
        hits = list(local.hits)
        warnings = list(local.warnings)
        decision = local.decision
        preview_spans: list[tuple[int, int, str]] = []
        for hit in hits:
            if hit.get("action") in {"block", "redact"}:
                for start, end in hit.get("spans") or []:
                    preview_spans.append((start, end, hit["category"]))
        redacted_preview = (
            engine.apply_redactions(text, preview_spans) if preview_spans else local.redacted_text
        )
        provider_used = False
        provider_error = None
        if use_provider:
            context = self._provider_context(tenant_id, policies, stage=stage, model=model)
            if context is not None and decision != "block":
                provider_used = True
                outcome = await self._call_provider(
                    tenant_id, context, [text], request_id="test", stage=stage, model=model,
                    update_health=False,
                )
                if outcome["ok"]:
                    phits = self._provider_hits(context, outcome["result"])
                    hits.extend(phits)
                    for hit in phits:
                        if hit["action"] == "warn":
                            warnings.append({
                                "policy_id": hit["policy_id"], "rule_id": hit["rule_id"],
                                "category": hit["category"], "action": "warn",
                            })
                    decision = self._aggregate_decision(hits)
                    if decision == "block":
                        provider_blocks = [h for h in phits if h["action"] == "block"]
                        if provider_blocks and not any(h.get("spans") for h in hits if h["action"] == "redact"):
                            redacted_preview = f"[BLOCKED:{provider_blocks[0]['category']}]"
                else:
                    provider_error = outcome["error"].code
                    if context["fail_mode"] == "fail_closed":
                        decision = "block"
                        redacted_preview = "[BLOCKED:guardrail_provider_unavailable]"
                    else:
                        warnings.append({"code": "guardrail_provider_unavailable"})
        return {
            "decision": decision, "provider_used": provider_used,
            "provider_error": provider_error,
            "hits": [engine.public_hit(hit) for hit in hits],
            "warnings": warnings, "redacted_preview": redacted_preview,
        }

    # ---- events query / export / cleanup ------------------------------
    def query_events(
        self, tenant_id: str, *, category: str | None = None, action: str | None = None,
        stage: str | None = None, model: str | None = None, date_from: str | None = None,
        date_to: str | None = None, limit: int = 100,
    ) -> dict[str, Any]:
        self.policies._tenant_exists(tenant_id)
        if category is not None and category not in CATEGORIES:
            raise _invalid("invalid_guardrail_filter", "invalid category")
        if action is not None and action not in EVENT_ACTIONS:
            raise _invalid("invalid_guardrail_filter", "invalid action")
        if stage is not None and stage not in EVENT_STAGES:
            raise _invalid("invalid_guardrail_filter", "invalid stage")
        start = _parse_time(date_from)
        finish = _parse_time(date_to)
        clauses = ["tenant_id = ?"]
        values: list[Any] = [tenant_id]
        for column, value in (
            ("category", category), ("action", action), ("stage", stage), ("model", model),
        ):
            if value:
                clauses.append(f"{column} = ?")
                values.append(value)
        if start:
            clauses.append("created_at >= ?")
            values.append(start)
        if finish:
            clauses.append("created_at < ?")
            values.append(finish)
        where = " AND ".join(clauses)
        limit = max(1, min(int(limit), 500))
        with self.store._connect() as connection:
            rows = connection.execute(
                f"SELECT * FROM guardrail_events WHERE {where} ORDER BY created_at DESC, rowid DESC LIMIT ?",
                [*values, limit],
            ).fetchall()
            total = int(connection.execute(
                f"SELECT COUNT(*) FROM guardrail_events WHERE {where}", values
            ).fetchone()[0])
            summaries = {}
            for column, key in (("category", "by_category"), ("action", "by_action"),
                                ("stage", "by_stage"), ("result", "by_result")):
                summary_rows = connection.execute(
                    f"SELECT {column} AS key, COUNT(*) AS count FROM guardrail_events WHERE {where}"
                    f" GROUP BY {column}",
                    values,
                ).fetchall()
                summaries[key] = {row["key"]: int(row["count"]) for row in summary_rows if row["key"] is not None}
        return {
            "tenant_id": tenant_id,
            "events": [dict(row) for row in rows],
            "total": total,
            "summary": summaries,
        }

    def export_events(
        self, tenant_id: str, *, category: str | None = None, action: str | None = None,
        stage: str | None = None, model: str | None = None, date_from: str | None = None,
        date_to: str | None = None,
    ) -> list[dict[str, Any]]:
        self.query_events(
            tenant_id, category=category, action=action, stage=stage, model=model,
            date_from=date_from, date_to=date_to, limit=1,
        )
        # fetch up to 5000 in ascending order
        clauses = ["tenant_id = ?"]
        values: list[Any] = [tenant_id]
        for column, value in (("category", category), ("action", action), ("stage", stage), ("model", model)):
            if value:
                clauses.append(f"{column} = ?")
                values.append(value)
        start = _parse_time(date_from)
        finish = _parse_time(date_to)
        if start:
            clauses.append("created_at >= ?")
            values.append(start)
        if finish:
            clauses.append("created_at < ?")
            values.append(finish)
        with self.store._connect() as connection:
            rows = connection.execute(
                f"SELECT * FROM guardrail_events WHERE {' AND '.join(clauses)}"
                " ORDER BY created_at ASC, rowid ASC LIMIT 5000",
                values,
            ).fetchall()
        return [dict(row) for row in rows]

    def check_schedule(self) -> dict[str, int]:
        days = int(self.store.config().get("event_retention_days") or 90)
        cutoff = (self.store.now() - datetime.timedelta(days=days)).replace(microsecond=0).isoformat()
        with self.store.tx() as connection:
            cursor = connection.execute(
                "DELETE FROM guardrail_events WHERE created_at < ?", (cutoff,)
            )
            return {"purged": int(cursor.rowcount or 0)}
