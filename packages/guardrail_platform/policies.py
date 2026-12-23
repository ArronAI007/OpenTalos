"""Guardrail policy/rule/template/config validation, persistence and audit (020 US1)."""

from __future__ import annotations

import json
import re
import sqlite3
import uuid
from collections.abc import Callable
from typing import Any

from billing_platform.auth import BillingError

from guardrail_platform.bounds import (
    ACTIONS,
    CATEGORIES,
    CONFIG_BOUNDS,
    DEFAULT_CONFIG,
    FAIL_MODES,
    MATCH_TYPES,
    PROVIDER_CATEGORIES,
    STAGES,
)
from guardrail_platform.errors import GuardrailError
from guardrail_platform.store import GuardrailStore

POLICY_WRITABLE = {
    "name", "description", "enabled", "priority", "stage", "scope_models",
    "allowlist", "stream_buffer_chars", "fail_mode", "use_external_provider",
}
RULE_WRITABLE = {
    "name", "category", "match_type", "action", "stage", "patterns",
    "threshold", "priority", "enabled", "display_label",
}
POLICY_IMMUTABLE = {
    "id", "tenant_id", "is_template", "created_at", "updated_at",
    "created_by_member_id", "updated_by_member_id", "rules",
}
RULE_IMMUTABLE = {
    "id", "policy_id", "tenant_id", "created_at", "updated_at",
    "created_by_member_id", "updated_by_member_id",
}


def _invalid(code: str, message: str, status: int = 400) -> GuardrailError:
    return GuardrailError(code, message, status_code=status)


def _clean_str(value: Any, field: str, *, minimum: int = 1, maximum: int = 200) -> str:
    if not isinstance(value, str):
        raise _invalid("invalid_guardrail_policy", f"{field} must be a string")
    cleaned = value.strip() if field == "name" else value
    if not (minimum <= len(cleaned) <= maximum):
        raise _invalid("invalid_guardrail_policy", f"{field} must be {minimum}-{maximum} characters")
    return cleaned


def _clean_bool(value: Any, field: str, code: str) -> bool:
    if not isinstance(value, bool):
        raise _invalid(code, f"{field} must be boolean")
    return value


def _clean_int(value: Any, field: str, minimum: int, maximum: int, code: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or not minimum <= value <= maximum:
        raise _invalid(code, f"{field} must be integer in {minimum}..{maximum}")
    return value


def _clean_string_list(value: Any, field: str, *, max_items: int, max_len: int) -> list[str]:
    if not isinstance(value, list) or len(value) > max_items:
        raise _invalid("invalid_guardrail_policy", f"{field} must be an array of at most {max_items} items")
    result: list[str] = []
    for item in value:
        if not isinstance(item, str) or not item.strip() or len(item) > max_len:
            raise _invalid("invalid_guardrail_policy", f"{field} items must be 1-{max_len} characters")
        result.append(item.strip())
    return result


def validate_policy_payload(
    data: dict[str, Any], *, partial: bool, config: dict[str, Any]
) -> dict[str, Any]:
    if not isinstance(data, dict):
        raise _invalid("invalid_guardrail_policy", "payload must be an object")
    if partial:
        forbidden = set(data) & POLICY_IMMUTABLE
        if forbidden:
            raise _invalid("invalid_guardrail_policy", f"fields cannot be updated: {sorted(forbidden)}")
    unknown = set(data) - POLICY_WRITABLE
    if unknown:
        raise _invalid("invalid_guardrail_policy", f"unknown fields: {sorted(unknown)}")
    cleaned: dict[str, Any] = {}
    if "name" in data:
        cleaned["name"] = _clean_str(data["name"], "name")
    elif not partial:
        raise _invalid("invalid_guardrail_policy", "name is required")
    if "description" in data:
        if not isinstance(data["description"], str) or len(data["description"]) > 300:
            raise _invalid("invalid_guardrail_policy", "description must be <= 300 characters")
        cleaned["description"] = data["description"]
    if "enabled" in data:
        cleaned["enabled"] = _clean_bool(data["enabled"], "enabled", "invalid_guardrail_policy")
    if "priority" in data:
        cleaned["priority"] = _clean_int(data["priority"], "priority", 1, 1000, "invalid_guardrail_policy")
    if "stage" in data:
        if data["stage"] not in STAGES:
            raise _invalid("invalid_guardrail_policy", "invalid stage")
        cleaned["stage"] = data["stage"]
    if "scope_models" in data:
        cleaned["scope_models"] = _clean_string_list(
            data["scope_models"], "scope_models", max_items=200, max_len=200
        )
    if "allowlist" in data:
        cleaned["allowlist"] = _clean_string_list(
            data["allowlist"], "allowlist", max_items=100, max_len=100
        )
    max_buffer = min(4096, int(config.get("stream_buffer_max_chars") or 4096))
    if "stream_buffer_chars" in data:
        cleaned["stream_buffer_chars"] = _clean_int(
            data["stream_buffer_chars"], "stream_buffer_chars", 64, max_buffer, "invalid_guardrail_policy"
        )
    elif not partial:
        cleaned["stream_buffer_chars"] = min(
            int(config.get("stream_buffer_default_chars") or 512), max_buffer
        )
    if "fail_mode" in data:
        if data["fail_mode"] not in FAIL_MODES:
            raise _invalid("invalid_guardrail_policy", "invalid fail_mode")
        cleaned["fail_mode"] = data["fail_mode"]
    if "use_external_provider" in data:
        cleaned["use_external_provider"] = _clean_bool(
            data["use_external_provider"], "use_external_provider", "invalid_guardrail_policy"
        )
    if not partial:
        cleaned.setdefault("description", "")
        cleaned.setdefault("enabled", False)
        cleaned.setdefault("priority", 100)
        cleaned.setdefault("stage", "both")
        cleaned.setdefault("scope_models", [])
        cleaned.setdefault("allowlist", [])
        cleaned.setdefault("fail_mode", "fail_closed")
        cleaned.setdefault("use_external_provider", True)
    return cleaned


def validate_rule_payload(data: dict[str, Any], *, partial: bool) -> dict[str, Any]:
    if not isinstance(data, dict):
        raise _invalid("invalid_guardrail_rule", "payload must be an object")
    if partial:
        forbidden = set(data) & RULE_IMMUTABLE
        if forbidden:
            raise _invalid("invalid_guardrail_rule", f"fields cannot be updated: {sorted(forbidden)}")
    unknown = set(data) - RULE_WRITABLE
    if unknown:
        raise _invalid("invalid_guardrail_rule", f"unknown fields: {sorted(unknown)}")
    cleaned: dict[str, Any] = {}
    if "name" in data:
        if not isinstance(data["name"], str) or not data["name"].strip() or len(data["name"].strip()) > 80:
            raise _invalid("invalid_guardrail_rule", "name must be 1-80 characters")
        cleaned["name"] = data["name"].strip()
    elif not partial:
        raise _invalid("invalid_guardrail_rule", "name is required")
    for field, allowed in (
        ("category", CATEGORIES), ("match_type", MATCH_TYPES), ("action", ACTIONS), ("stage", STAGES)
    ):
        if field in data:
            if data[field] not in allowed:
                raise _invalid("invalid_guardrail_rule", f"invalid {field}")
            cleaned[field] = data[field]
        elif not partial and field not in {"stage"}:
            raise _invalid("invalid_guardrail_rule", f"{field} is required")
    if "patterns" in data:
        patterns = data["patterns"]
        if not isinstance(patterns, list) or len(patterns) > 50:
            raise _invalid("invalid_guardrail_rule", "patterns must be an array of at most 50 items")
        clean_patterns: list[str] = []
        for item in patterns:
            if not isinstance(item, str) or not item or len(item) > 500:
                raise _invalid("invalid_guardrail_rule", "patterns items must be 1-500 characters")
            clean_patterns.append(item)
        cleaned["patterns"] = clean_patterns
    elif not partial:
        cleaned["patterns"] = []
    if "threshold" in data:
        value = data["threshold"]
        if value is not None and (
            isinstance(value, bool) or not isinstance(value, (int, float)) or not 0 <= float(value) <= 1
        ):
            raise _invalid("invalid_guardrail_rule", "threshold must be 0..1 or null")
        cleaned["threshold"] = None if value is None else float(value)
    elif not partial:
        cleaned["threshold"] = None
    if "priority" in data:
        cleaned["priority"] = _clean_int(data["priority"], "priority", 1, 1000, "invalid_guardrail_rule")
    elif not partial:
        cleaned["priority"] = 100
    if "enabled" in data:
        cleaned["enabled"] = _clean_bool(data["enabled"], "enabled", "invalid_guardrail_rule")
    elif not partial:
        cleaned["enabled"] = True
    if "display_label" in data:
        label = data["display_label"]
        if label is not None and (not isinstance(label, str) or len(label) > 80):
            raise _invalid("invalid_guardrail_rule", "display_label must be <= 80 characters or null")
        cleaned["display_label"] = label or None
    elif not partial:
        cleaned["display_label"] = None
    if not partial:
        cleaned.setdefault("stage", "both")
    # cross-field validation using merged values for partial update (caller passes merged? validate only provided)
    merged = dict(data)
    for key in ("category", "match_type", "action", "stage", "patterns", "threshold", "display_label"):
        if key in merged and key in cleaned:
            merged[key] = cleaned[key]
    if partial:
        return cleaned
    category = cleaned["category"]
    match_type = cleaned["match_type"]
    action = cleaned["action"]
    patterns = cleaned["patterns"]
    threshold = cleaned["threshold"]
    label = cleaned["display_label"]
    if category == "custom":
        if match_type not in {"regex", "keyword"}:
            raise _invalid("invalid_guardrail_rule", "custom category requires regex or keyword match_type")
    else:
        if label is not None:
            raise _invalid("invalid_guardrail_rule", "display_label is only allowed for custom category")
        if match_type == "builtin" and category not in {c for c in CATEGORIES if c != "custom"}:
            raise _invalid("invalid_guardrail_rule", "builtin match type requires a built-in category")
    if match_type == "provider":
        if category not in PROVIDER_CATEGORIES:
            raise _invalid("invalid_guardrail_rule", "provider rules cannot use custom category")
        if action == "redact":
            raise _invalid("invalid_guardrail_rule", "provider rules only support block or warn")
        if patterns:
            raise _invalid("invalid_guardrail_rule", "provider rules must not define patterns")
        if threshold is None:
            raise _invalid("invalid_guardrail_rule", "provider rule requires threshold")
    else:
        if threshold is not None:
            raise _invalid("invalid_guardrail_rule", "threshold is only allowed for provider rules")
    if match_type == "regex":
        if not patterns:
            raise _invalid("invalid_guardrail_rule", "regex rule requires at least one pattern")
        for pattern in patterns:
            try:
                re.compile(pattern)
            except re.error as error:
                raise _invalid("invalid_guardrail_rule", f"invalid regex: {error}") from error
    if match_type == "keyword" and not patterns:
        raise _invalid("invalid_guardrail_rule", "keyword rule requires at least one pattern")
    return cleaned


class PolicyService:
    def __init__(
        self, store: GuardrailStore, billing, *,
        url_validator: Callable[[str], Any] | None = None,
        plugin_validator: Callable[[str], Any] | None = None,
        vault=None,
    ) -> None:
        self.store = store
        self.billing = billing
        self.billing_default = getattr(billing, "default_tenant_id", lambda: None)
        self.url_validator = url_validator
        self.plugin_validator = plugin_validator
        self.vault = vault

    # ---- helpers -------------------------------------------------------
    def _actor(self, actor: dict[str, Any] | None) -> dict[str, Any]:
        actor = actor or {}
        kind = actor.get("actor_type") or (
            "admin_key" if actor.get("kind") == "admin_key" else (
                "local" if actor.get("local") else "member"
            )
        )
        label = actor.get("actor_label") or actor.get("username")
        if not label and actor.get("kind") == "admin_key":
            label = f"key:{str(actor.get('key_prefix') or '')[:12]}"
        member_id = actor.get("member_id") or (actor.get("id") if actor.get("kind") != "admin_key" else None)
        return {"member_id": member_id, "actor_type": str(kind)[:32],
                "actor_label": str(label)[:200] if label else None}

    def audit(
        self, tenant_id: str | None, action: str, actor: dict[str, Any] | None,
        details: dict[str, Any], *, target_type: str | None = None, target_id: str | None = None,
        result: str = "ok", reason: str | None = None, client_ip: str | None = None,
    ) -> None:
        info = self._actor(actor)
        self.billing.store.audit(
            tenant_id, info["member_id"], action, details,
            actor_type=info["actor_type"], actor_label=info["actor_label"],
            target_type=target_type, target_id=target_id, result=result, reason=reason,
            client_ip=client_ip,
        )

    def _tenant_exists(self, tenant_id: str) -> None:
        try:
            self.billing.auth.get_tenant(tenant_id)
        except BillingError as error:
            raise GuardrailError("tenant_not_found", "tenant not found", status_code=404) from error

    @staticmethod
    def _policy_row(row: sqlite3.Row) -> dict[str, Any]:
        value = dict(row)
        value["is_template"] = bool(value["is_template"])
        value["enabled"] = bool(value["enabled"])
        value["use_external_provider"] = bool(value["use_external_provider"])
        for field in ("scope_models", "allowlist"):
            try:
                value[field] = json.loads(value.get(field) or "[]")
            except (TypeError, json.JSONDecodeError):
                value[field] = []
        return value

    @staticmethod
    def _rule_row(row: sqlite3.Row) -> dict[str, Any]:
        value = dict(row)
        value["enabled"] = bool(value["enabled"])
        try:
            value["patterns"] = json.loads(value.get("patterns") or "[]")
        except (TypeError, json.JSONDecodeError):
            value["patterns"] = []
        return value

    def _rules_for(self, policy_id: str, existing=None) -> list[dict[str, Any]]:
        def query(conn: sqlite3.Connection):
            rows = conn.execute(
                "SELECT * FROM guardrail_rules WHERE policy_id = ?"
                " ORDER BY priority ASC, created_at ASC, id ASC",
                (policy_id,),
            ).fetchall()
            return [self._rule_row(row) for row in rows]

        if existing is not None:
            return query(existing)
        with self.store._connect() as connection:
            return query(connection)

    def _policy_payload(self, row: sqlite3.Row) -> dict[str, Any]:
        policy = self._policy_row(row)
        policy["rules"] = self._rules_for(policy["id"])
        return policy

    def _get_policy_row(
        self, policy_id: str, *, tenant_id: str | None = None, allow_template: bool = False
    ) -> sqlite3.Row:
        with self.store._connect() as connection:
            row = connection.execute(
                "SELECT * FROM guardrail_policies WHERE id = ?", (policy_id,)
            ).fetchone()
        if row is None or (bool(row["is_template"]) and not allow_template):
            raise GuardrailError("guardrail_policy_not_found", "guardrail policy not found", status_code=404)
        if tenant_id is not None and row["tenant_id"] != tenant_id:
            raise GuardrailError("guardrail_policy_not_found", "guardrail policy not found", status_code=404)
        return row

    def _get_rule_row(self, rule_id: str, tenant_id: str | None = None) -> sqlite3.Row:
        with self.store._connect() as connection:
            row = connection.execute(
                "SELECT * FROM guardrail_rules WHERE id = ?", (rule_id,)
            ).fetchone()
        if row is None or (tenant_id is not None and row["tenant_id"] != tenant_id):
            raise GuardrailError("guardrail_rule_not_found", "guardrail rule not found", status_code=404)
        return row

    # ---- policies ------------------------------------------------------
    def list_policies(self, tenant_id: str) -> list[dict[str, Any]]:
        self._tenant_exists(tenant_id)
        with self.store._connect() as connection:
            rows = connection.execute(
                "SELECT * FROM guardrail_policies WHERE tenant_id = ? AND is_template = 0"
                " ORDER BY priority ASC, created_at ASC, id ASC",
                (tenant_id,),
            ).fetchall()
        return [self._policy_payload(row) for row in rows]

    def get_policy(self, policy_id: str, tenant_id: str) -> dict[str, Any]:
        self._tenant_exists(tenant_id)
        row = self._get_policy_row(policy_id, tenant_id=tenant_id)
        return self._policy_payload(row)

    def create_policy(
        self, tenant_id: str, data: dict[str, Any], actor=None, *, client_ip=None
    ) -> dict[str, Any]:
        self._tenant_exists(tenant_id)
        config = self.store.config()
        payload = validate_policy_payload(data, partial=False, config=config)
        limit = int(config.get("max_policies_per_tenant") or 20)
        with self.store._connect() as connection:
            count = int(connection.execute(
                "SELECT COUNT(*) FROM guardrail_policies WHERE tenant_id = ? AND is_template = 0",
                (tenant_id,),
            ).fetchone()[0])
        if count >= limit:
            raise GuardrailError("policy_limit_reached", "tenant policy limit reached", status_code=409)
        policy_id = uuid.uuid4().hex
        stamp = self.store.now_iso()
        info = self._actor(actor)
        with self.store.tx() as connection:
            connection.execute(
                "INSERT INTO guardrail_policies (id, tenant_id, is_template, name, description, enabled,"
                " priority, stage, scope_models, allowlist, stream_buffer_chars, fail_mode,"
                " use_external_provider, created_at, updated_at, created_by_member_id, updated_by_member_id)"
                " VALUES (?, ?, 0, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    policy_id, tenant_id, payload["name"], payload["description"],
                    int(payload["enabled"]), payload["priority"], payload["stage"],
                    json.dumps(payload["scope_models"]), json.dumps(payload["allowlist"]),
                    payload["stream_buffer_chars"], payload["fail_mode"],
                    int(payload["use_external_provider"]), stamp, stamp,
                    info["member_id"], info["member_id"],
                ),
            )
        result = self.get_policy(policy_id, tenant_id)
        self.audit(tenant_id, "guardrail.policy.created", actor,
                   {"policy_id": policy_id, "name": result["name"], "enabled": result["enabled"],
                    "priority": result["priority"], "stage": result["stage"]},
                   target_type="policy", target_id=policy_id, client_ip=client_ip)
        return result

    def update_policy(
        self, policy_id: str, tenant_id: str, data: dict[str, Any], actor=None, *, client_ip=None
    ) -> dict[str, Any]:
        row = self._get_policy_row(policy_id, tenant_id=tenant_id)
        config = self.store.config()
        payload = validate_policy_payload(data, partial=True, config=config)
        if not payload:
            return self._policy_payload(row)
        if "stream_buffer_chars" in payload:
            max_buffer = min(4096, int(config.get("stream_buffer_max_chars") or 4096))
            if not 64 <= payload["stream_buffer_chars"] <= max_buffer:
                raise _invalid("invalid_guardrail_policy", "stream_buffer_chars out of bounds")
        stamp = self.store.now_iso()
        info = self._actor(actor)
        fields: list[str] = []
        values: list[Any] = []
        for key, value in payload.items():
            if key in {"scope_models", "allowlist"}:
                value = json.dumps(value)
            elif key in {"enabled", "use_external_provider"}:
                value = int(bool(value))
            fields.append(f"{key} = ?")
            values.append(value)
        fields.extend(["updated_at = ?", "updated_by_member_id = ?"])
        values.extend([stamp, info["member_id"], policy_id, tenant_id])
        with self.store.tx() as connection:
            connection.execute(
                f"UPDATE guardrail_policies SET {', '.join(fields)} WHERE id = ? AND tenant_id = ?",
                values,
            )
        result = self.get_policy(policy_id, tenant_id)
        self.audit(tenant_id, "guardrail.policy.updated", actor,
                   {"policy_id": policy_id, "name": result["name"], "changed": sorted(payload)},
                   target_type="policy", target_id=policy_id, client_ip=client_ip)
        return result

    def delete_policy(self, policy_id: str, tenant_id: str, actor=None, *, client_ip=None) -> dict[str, Any]:
        self._get_policy_row(policy_id, tenant_id=tenant_id)
        with self.store.tx() as connection:
            connection.execute(
                "DELETE FROM guardrail_policies WHERE id = ? AND tenant_id = ?", (policy_id, tenant_id)
            )
        self.audit(tenant_id, "guardrail.policy.deleted", actor, {"policy_id": policy_id},
                   target_type="policy", target_id=policy_id, client_ip=client_ip)
        return {"ok": True, "id": policy_id}

    # ---- rules ---------------------------------------------------------
    def list_rules(self, policy_id: str, tenant_id: str) -> list[dict[str, Any]]:
        self._get_policy_row(policy_id, tenant_id=tenant_id)
        return self._rules_for(policy_id)

    def get_rule(self, rule_id: str, tenant_id: str | None = None) -> dict[str, Any]:
        row = self._get_rule_row(rule_id, tenant_id=tenant_id)
        return self._rule_row(row)

    def _check_rule_limit(self, policy_id: str, tenant_id: str) -> None:
        limit = int(self.store.config().get("max_rules_per_policy") or 100)
        with self.store._connect() as connection:
            count = int(connection.execute(
                "SELECT COUNT(*) FROM guardrail_rules WHERE policy_id = ?", (policy_id,)
            ).fetchone()[0])
        if count >= limit:
            raise GuardrailError("rule_limit_reached", "policy rule limit reached", status_code=409)

    def _insert_rule(
        self, connection: sqlite3.Connection, policy_id: str, tenant_id: str | None,
        payload: dict[str, Any], stamp: str, member_id: str | None,
    ) -> str:
        rule_id = uuid.uuid4().hex
        connection.execute(
            "INSERT INTO guardrail_rules (id, policy_id, tenant_id, name, category, match_type,"
            " action, stage, patterns, threshold, priority, enabled, display_label,"
            " created_at, updated_at, created_by_member_id, updated_by_member_id)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                rule_id, policy_id, tenant_id, payload["name"], payload["category"],
                payload["match_type"], payload["action"], payload["stage"],
                json.dumps(payload["patterns"]), payload["threshold"], payload["priority"],
                int(payload["enabled"]), payload.get("display_label"),
                stamp, stamp, member_id, member_id,
            ),
        )
        return rule_id

    def create_rule(
        self, policy_id: str, tenant_id: str, data: dict[str, Any], actor=None, *, client_ip=None
    ) -> dict[str, Any]:
        self._get_policy_row(policy_id, tenant_id=tenant_id)
        self._check_rule_limit(policy_id, tenant_id)
        payload = validate_rule_payload(data, partial=False)
        stamp = self.store.now_iso()
        info = self._actor(actor)
        with self.store.tx() as connection:
            rule_id = self._insert_rule(connection, policy_id, tenant_id, payload, stamp, info["member_id"])
        rule = self.get_rule(rule_id, tenant_id)
        self.audit(tenant_id, "guardrail.rule.created", actor,
                   {"rule_id": rule_id, "policy_id": policy_id, "name": rule["name"],
                    "category": rule["category"], "action": rule["action"],
                    "match_type": rule["match_type"], "stage": rule["stage"],
                    "pattern_count": len(rule["patterns"]), "priority": rule["priority"],
                    "enabled": rule["enabled"]},
                   target_type="rule", target_id=rule_id, client_ip=client_ip)
        return rule

    def update_rule(
        self, rule_id: str, tenant_id: str, data: dict[str, Any], actor=None, *, client_ip=None
    ) -> dict[str, Any]:
        row = self._get_rule_row(rule_id, tenant_id=tenant_id)
        payload = validate_rule_payload(data, partial=True)
        if not payload:
            return self._rule_row(row)
        current = self._rule_row(row)
        merged = {**current, **payload}
        # re-validate cross-field constraints on merged rule
        merged_payload = validate_rule_payload({
            "name": merged["name"], "category": merged["category"],
            "match_type": merged["match_type"], "action": merged["action"],
            "stage": merged["stage"], "patterns": merged["patterns"],
            "threshold": merged["threshold"], "priority": merged["priority"],
            "enabled": merged["enabled"], "display_label": merged["display_label"],
        }, partial=False)
        payload = {**payload, **merged_payload}
        stamp = self.store.now_iso()
        info = self._actor(actor)
        fields: list[str] = []
        values: list[Any] = []
        for key, value in payload.items():
            if key == "patterns":
                value = json.dumps(value)
            elif key == "enabled":
                value = int(bool(value))
            fields.append(f"{key} = ?")
            values.append(value)
        fields.extend(["updated_at = ?", "updated_by_member_id = ?"])
        values.extend([stamp, info["member_id"], rule_id, tenant_id])
        with self.store.tx() as connection:
            connection.execute(
                f"UPDATE guardrail_rules SET {', '.join(fields)} WHERE id = ? AND tenant_id = ?",
                values,
            )
        rule = self.get_rule(rule_id, tenant_id)
        self.audit(tenant_id, "guardrail.rule.updated", actor,
                   {"rule_id": rule_id, "policy_id": rule["policy_id"], "changed": sorted(payload),
                    "category": rule["category"], "action": rule["action"],
                    "match_type": rule["match_type"], "stage": rule["stage"],
                    "pattern_count": len(rule["patterns"])},
                   target_type="rule", target_id=rule_id, client_ip=client_ip)
        return rule

    def delete_rule(self, rule_id: str, tenant_id: str, actor=None, *, client_ip=None) -> dict[str, Any]:
        row = self._get_rule_row(rule_id, tenant_id=tenant_id)
        with self.store.tx() as connection:
            connection.execute("DELETE FROM guardrail_rules WHERE id = ?", (rule_id,))
        self.audit(tenant_id, "guardrail.rule.deleted", actor,
                   {"rule_id": rule_id, "policy_id": row["policy_id"]},
                   target_type="rule", target_id=rule_id, client_ip=client_ip)
        return {"ok": True, "id": rule_id}

    # ---- template ------------------------------------------------------
    def get_template(self) -> dict[str, Any] | None:
        with self.store._connect() as connection:
            row = connection.execute(
                "SELECT * FROM guardrail_policies WHERE is_template = 1 LIMIT 1"
            ).fetchone()
        return self._policy_payload(row) if row is not None else None

    def replace_template(self, data: dict[str, Any], actor=None, *, client_ip=None) -> dict[str, Any]:
        if not isinstance(data, dict):
            raise _invalid("invalid_guardrail_policy", "payload must be an object")
        rules_data = data.get("rules", [])
        if not isinstance(rules_data, list):
            raise _invalid("invalid_guardrail_policy", "rules must be an array")
        config = self.store.config()
        policy_fields = {k: v for k, v in data.items() if k != "rules"}
        if "is_template" in policy_fields or "tenant_id" in policy_fields:
            raise _invalid("invalid_guardrail_policy", "template cannot set is_template/tenant_id")
        payload = validate_policy_payload(policy_fields, partial=False, config=config)
        if len(rules_data) > int(config.get("max_rules_per_policy") or 100):
            raise GuardrailError("rule_limit_reached", "template rule limit reached", status_code=409)
        validated_rules = [validate_rule_payload(rule, partial=False) for rule in rules_data]
        stamp = self.store.now_iso()
        info = self._actor(actor)
        template_id = uuid.uuid4().hex
        with self.store.tx() as connection:
            connection.execute("DELETE FROM guardrail_policies WHERE is_template = 1")
            connection.execute(
                "INSERT INTO guardrail_policies (id, tenant_id, is_template, name, description, enabled,"
                " priority, stage, scope_models, allowlist, stream_buffer_chars, fail_mode,"
                " use_external_provider, created_at, updated_at, created_by_member_id, updated_by_member_id)"
                " VALUES (?, NULL, 1, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    template_id, payload["name"], payload["description"], int(payload["enabled"]),
                    payload["priority"], payload["stage"], json.dumps(payload["scope_models"]),
                    json.dumps(payload["allowlist"]), payload["stream_buffer_chars"],
                    payload["fail_mode"], int(payload["use_external_provider"]), stamp, stamp,
                    info["member_id"], info["member_id"],
                ),
            )
            for rule in validated_rules:
                self._insert_rule(connection, template_id, None, rule, stamp, info["member_id"])
        template = self.get_template()
        assert template is not None
        self.audit(None, "guardrail.template.updated", actor,
                   {"template_id": template_id, "name": template["name"],
                    "rule_count": len(template["rules"]), "enabled": template["enabled"]},
                   target_type="template", target_id=template_id, client_ip=client_ip)
        return template

    def delete_template(self, actor=None, *, client_ip=None) -> dict[str, Any]:
        with self.store.tx() as connection:
            row = connection.execute(
                "SELECT id FROM guardrail_policies WHERE is_template = 1 LIMIT 1"
            ).fetchone()
            if row is not None:
                connection.execute("DELETE FROM guardrail_policies WHERE id = ?", (row["id"],))
        self.audit(None, "guardrail.template.updated", actor,
                   {"deleted": True, "template_id": row["id"] if row is not None else None},
                   target_type="template", target_id=row["id"] if row is not None else None,
                   client_ip=client_ip)
        return {"ok": True, "duplicate": row is None}

    def apply_template(
        self, tenant_id: str, *, enabled: bool = False, actor=None, client_ip=None, auto: bool = False
    ) -> dict[str, Any]:
        self._tenant_exists(tenant_id)
        if not isinstance(enabled, bool):
            raise _invalid("invalid_guardrail_policy", "enabled must be boolean")
        template = self.get_template()
        if template is None:
            raise GuardrailError("guardrail_template_not_found", "platform guardrail template not found", status_code=404)
        config = self.store.config()
        if template["stream_buffer_chars"] > min(4096, int(config.get("stream_buffer_max_chars") or 4096)):
            raise _invalid("invalid_guardrail_policy", "template stream_buffer_chars exceeds platform maximum")
        stamp = self.store.now_iso()
        info = self._actor(actor)
        policy_id = uuid.uuid4().hex
        with self.store.tx() as connection:
            connection.execute(
                "INSERT INTO guardrail_policies (id, tenant_id, is_template, name, description, enabled,"
                " priority, stage, scope_models, allowlist, stream_buffer_chars, fail_mode,"
                " use_external_provider, created_at, updated_at, created_by_member_id, updated_by_member_id)"
                " VALUES (?, ?, 0, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    policy_id, tenant_id, template["name"], template["description"], int(enabled),
                    template["priority"], template["stage"], json.dumps(template["scope_models"]),
                    json.dumps(template["allowlist"]), template["stream_buffer_chars"],
                    template["fail_mode"], int(template["use_external_provider"]), stamp, stamp,
                    info["member_id"], info["member_id"],
                ),
            )
            for rule in template["rules"]:
                payload = {
                    key: rule[key] for key in RULE_WRITABLE
                }
                self._insert_rule(connection, policy_id, tenant_id, payload, stamp, info["member_id"])
        policy = self.get_policy(policy_id, tenant_id)
        self.audit(tenant_id, "guardrail.template.applied", actor,
                   {"policy_id": policy_id, "template_id": template["id"], "enabled": enabled, "auto": auto},
                   target_type="policy", target_id=policy_id, client_ip=client_ip)
        return policy

    def on_tenant_created(self, tenant_id: str, actor: dict[str, Any] | None = None) -> None:
        config = self.store.config()
        if not config.get("auto_apply_platform_template"):
            return
        if self.get_template() is None:
            return
        self.apply_template(
            tenant_id, enabled=False, actor=actor or {"actor_type": "system", "actor_label": "default-template"},
            auto=True,
        )

    # ---- platform config ----------------------------------------------
    def config(self) -> dict[str, Any]:
        return self.store.config()

    def update_config(self, data: dict[str, Any], actor=None, *, client_ip=None) -> dict[str, Any]:
        if not isinstance(data, dict):
            raise _invalid("invalid_guardrail_config", "config must be an object")
        unknown = set(data) - set(DEFAULT_CONFIG)
        if unknown:
            raise _invalid("invalid_guardrail_config", f"unknown config keys: {sorted(unknown)}")
        current = self.store.config()
        merged = {**current, **data}
        for key, value in data.items():
            if key in {"external_provider_allowed", "auto_apply_platform_template"}:
                if not isinstance(value, bool):
                    raise _invalid("invalid_guardrail_config", f"{key} must be boolean")
            else:
                low, high = CONFIG_BOUNDS[key]
                if isinstance(value, bool) or not isinstance(value, int) or not low <= value <= high:
                    raise _invalid("invalid_guardrail_config", f"{key} must be integer in {low}..{high}")
        if int(merged["stream_buffer_max_chars"]) < int(merged["stream_buffer_default_chars"]):
            raise _invalid("invalid_guardrail_config", "stream_buffer_max_chars must be >= default")
        for key in data:
            self.store.set_config(key, merged[key])
        self.audit(None, "guardrail.config.updated", actor,
                   {"changed": sorted(data), "values": {key: merged[key] for key in sorted(data)}},
                   target_type="config", target_id="guardrail", client_ip=client_ip)
        return self.store.config()

    # ---- snapshot for gateway -----------------------------------------
    def enabled_policies(self, tenant_id: str) -> list[dict[str, Any]]:
        with self.store._connect() as connection:
            rows = connection.execute(
                "SELECT * FROM guardrail_policies WHERE tenant_id = ? AND is_template = 0 AND enabled = 1"
                " ORDER BY priority ASC, created_at ASC, id ASC",
                (tenant_id,),
            ).fetchall()
        policies = []
        for row in rows:
            item = self._policy_payload(row)
            item["rules"] = [r for r in item["rules"] if r["enabled"]]
            policies.append(item)
        return policies
