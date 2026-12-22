"""Plan definitions, tenant assignments and audit actions (019 US1)."""

from __future__ import annotations

import re
import sqlite3
import uuid
from typing import Any

from billing_platform.auth import BillingError

from governance_platform.errors import GovernanceError
from governance_platform.store import GovernanceStore

CODE_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{1,31}$")
_WRITABLE = {
    "code", "name", "description", "is_default", "allowed_models",
    "monthly_requests", "monthly_tokens", "monthly_cost_micros",
    "rpm", "tpm", "max_concurrency", "model_rate_limits", "overage_mode",
}
_IMMUTABLE_UPDATE = {
    "id", "code", "status", "created_at", "updated_at",
    "created_by_member_id", "updated_by_member_id", "archived_at",
}
_RATE_KEYS = ("rpm", "tpm", "max_concurrency")
_OVERRIDE_KEYS = {"model_pattern", "rpm", "tpm", "max_concurrency"}


def _invalid(message: str, code: str = "invalid_plan") -> GovernanceError:
    return GovernanceError(code, message, status_code=400)


def _clean_int(value: Any, field: str, minimum: int) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < minimum:
        raise _invalid(f"{field} must be an integer >= {minimum}")
    return value


def _clean_optional_int(value: Any, field: str, minimum: int) -> int | None:
    if value is None:
        return None
    return _clean_int(value, field, minimum)


def _clean_allowed_models(value: Any) -> list[str]:
    if not isinstance(value, list) or len(value) > 200:
        raise _invalid("allowed_models must be an array of at most 200 items")
    result: list[str] = []
    for item in value:
        if not isinstance(item, str) or not item.strip() or len(item) > 200:
            raise _invalid("allowed_models items must be 1-200 character strings")
        result.append(item.strip())
    return result


def _clean_model_rate_limits(value: Any) -> list[dict[str, Any]]:
    if not isinstance(value, list) or len(value) > 100:
        raise _invalid("model_rate_limits must be an array of at most 100 items")
    result: list[dict[str, Any]] = []
    seen: set[str] = set()
    for item in value:
        if not isinstance(item, dict):
            raise _invalid("model_rate_limits items must be objects")
        extra = set(item) - _OVERRIDE_KEYS
        if extra:
            raise _invalid(f"model_rate_limits unsupported keys: {sorted(extra)}")
        pattern = item.get("model_pattern")
        if not isinstance(pattern, str) or not pattern.strip() or len(pattern) > 200:
            raise _invalid("model_rate_limits model_pattern must be 1-200 characters")
        pattern = pattern.strip()
        if pattern in seen:
            raise _invalid(f"duplicate model_rate_limits pattern: {pattern}")
        seen.add(pattern)
        cleaned: dict[str, Any] = {"model_pattern": pattern}
        for key in _RATE_KEYS:
            if key in item and item[key] is not None:
                cleaned[key] = _clean_int(item[key], f"model_rate_limits.{key}", 1)
        if len(cleaned) == 1:
            raise _invalid("model_rate_limits item needs rpm, tpm or max_concurrency")
        result.append(cleaned)
    return result


def validate_plan_payload(data: dict[str, Any], *, partial: bool) -> dict[str, Any]:
    if not isinstance(data, dict):
        raise _invalid("plan payload must be an object")
    keys = set(data)
    if partial:
        forbidden = keys & _IMMUTABLE_UPDATE
        if forbidden:
            raise _invalid(f"fields cannot be updated: {sorted(forbidden)}")
    unknown = keys - _WRITABLE
    if unknown:
        raise _invalid(f"unknown plan fields: {sorted(unknown)}")
    cleaned: dict[str, Any] = {}
    if "code" in data and not partial:
        code = data["code"]
        if not isinstance(code, str) or not CODE_RE.fullmatch(code):
            raise _invalid("code must match ^[a-z0-9][a-z0-9_-]{1,31}$")
        cleaned["code"] = code
    elif not partial:
        raise _invalid("code is required")
    if "name" in data:
        name = data["name"]
        if not isinstance(name, str) or not name.strip() or len(name.strip()) > 80:
            raise _invalid("name must be 1-80 characters")
        cleaned["name"] = name.strip()
    elif not partial:
        raise _invalid("name is required")
    if "description" in data:
        description = data["description"]
        if description is None or not isinstance(description, str) or len(description) > 300:
            raise _invalid("description must be a string <= 300 characters")
        cleaned["description"] = description
    if "is_default" in data:
        if not isinstance(data["is_default"], bool):
            raise _invalid("is_default must be boolean")
        cleaned["is_default"] = data["is_default"]
    if "allowed_models" in data:
        cleaned["allowed_models"] = _clean_allowed_models(data["allowed_models"])
    for key, field in (
        ("monthly_requests", "monthly_requests"),
        ("monthly_tokens", "monthly_tokens"),
        ("monthly_cost_micros", "monthly_cost_micros"),
    ):
        if key in data:
            cleaned[key] = _clean_optional_int(data[key], field, 0)
    for key in _RATE_KEYS:
        if key in data:
            cleaned[key] = _clean_optional_int(data[key], key, 1)
    if "model_rate_limits" in data:
        cleaned["model_rate_limits"] = _clean_model_rate_limits(data["model_rate_limits"])
    if "overage_mode" in data:
        if data["overage_mode"] not in {"block", "wallet"}:
            raise _invalid("overage_mode must be block or wallet")
        cleaned["overage_mode"] = data["overage_mode"]
    return cleaned


class PlanService:
    def __init__(self, store: GovernanceStore, billing) -> None:
        self.store = store
        self.billing = billing

    # ---- helpers -------------------------------------------------------
    def _actor(self, actor: dict[str, Any] | None) -> dict[str, Any]:
        actor = actor or {}
        kind = actor.get("actor_type") or (
            "admin_key" if actor.get("kind") == "admin_key" else (
                "local" if actor.get("local") else "member"
            )
        )
        label = actor.get("actor_label") or actor.get("username") or actor.get("actor_label")
        if not label and actor.get("kind") == "admin_key":
            label = f"key:{str(actor.get('key_prefix') or '')[:12]}"
        return {
            "member_id": actor.get("member_id") or actor.get("id") if actor.get("kind") != "admin_key" else None,
            "actor_type": str(kind)[:32],
            "actor_label": (str(label)[:200] if label else None),
        }

    def _audit(
        self, tenant_id: str | None, action: str, actor: dict[str, Any] | None,
        details: dict[str, Any], *, target_type: str = "plan", target_id: str | None = None,
        client_ip: str | None = None, reason: str | None = None,
    ) -> None:
        info = self._actor(actor)
        self.billing.store.audit(
            tenant_id, info["member_id"], action, details,
            actor_type=info["actor_type"], actor_label=info["actor_label"],
            target_type=target_type, target_id=target_id,
            client_ip=client_ip, reason=reason,
        )

    @staticmethod
    def _plan_or_404(connection: sqlite3.Connection, plan_id: str) -> dict[str, Any]:
        row = connection.execute("SELECT * FROM plans WHERE id = ?", (plan_id,)).fetchone()
        if row is None:
            raise GovernanceError("plan_not_found", "plan not found", status_code=404)
        return GovernanceStore.plan_row(row)

    def _get_connection_plan(self, plan_id: str) -> dict[str, Any]:
        with self.store._connect() as connection:
            return self._plan_or_404(connection, plan_id)

    def _tenant_exists(self, tenant_id: str) -> None:
        try:
            self.billing.auth.get_tenant(tenant_id)
        except BillingError as error:
            raise GovernanceError("tenant_not_found", "tenant not found", status_code=404) from error

    # ---- plan reads / CRUD --------------------------------------------
    def list_plans(self, *, status: str | None = None, limit: int = 100) -> list[dict[str, Any]]:
        if status is not None and status not in {"active", "archived"}:
            raise _invalid("status must be active or archived")
        limit = max(1, min(int(limit), 200))
        clauses: list[str] = []
        values: list[Any] = []
        if status:
            clauses.append("status = ?")
            values.append(status)
        where = f" WHERE {' AND '.join(clauses)}" if clauses else ""
        values.append(limit)
        with self.store._connect() as connection:
            rows = connection.execute(
                f"SELECT * FROM plans{where} ORDER BY created_at ASC, code ASC LIMIT ?", values
            ).fetchall()
        return [GovernanceStore.plan_row(row) for row in rows]

    def get_plan(self, plan_id: str) -> dict[str, Any]:
        return self._get_connection_plan(plan_id)

    def create_plan(
        self, data: dict[str, Any], actor: dict[str, Any] | None = None, *,
        client_ip: str | None = None,
    ) -> dict[str, Any]:
        payload = validate_plan_payload(data, partial=False)
        stamp = self.store.now_iso()
        plan_id = uuid.uuid4().hex
        values = {
            "description": "", "is_default": False, "allowed_models": [],
            "monthly_requests": None, "monthly_tokens": None, "monthly_cost_micros": None,
            "rpm": None, "tpm": None, "max_concurrency": None,
            "model_rate_limits": [], "overage_mode": "block",
        }
        values.update(payload)
        info = self._actor(actor)
        try:
            with self.store.tx() as connection:
                old_default = connection.execute(
                    "SELECT id, code FROM plans WHERE is_default = 1"
                ).fetchone()
                if old_default is not None and values["is_default"]:
                    connection.execute("UPDATE plans SET is_default = 0, updated_at = ? WHERE id = ?",
                                       (stamp, old_default["id"]))
                connection.execute(
                    "INSERT INTO plans (id, code, name, description, status, is_default,"
                    " allowed_models, monthly_requests, monthly_tokens, monthly_cost_micros,"
                    " rpm, tpm, max_concurrency, model_rate_limits, overage_mode,"
                    " created_at, updated_at, created_by_member_id, updated_by_member_id, archived_at)"
                    " VALUES (?, ?, ?, ?, 'active', ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, NULL)",
                    (
                        plan_id, values["code"], values["name"], values["description"],
                        int(bool(values["is_default"])),
                        __import__("json").dumps(values["allowed_models"]),
                        values["monthly_requests"], values["monthly_tokens"],
                        values["monthly_cost_micros"], values["rpm"], values["tpm"],
                        values["max_concurrency"],
                        __import__("json").dumps(values["model_rate_limits"]),
                        values["overage_mode"], stamp, stamp,
                        info["member_id"], info["member_id"],
                    ),
                )
        except sqlite3.IntegrityError as error:
            raise GovernanceError("plan_code_conflict", "plan code already exists", status_code=409) from error
        plan = self.get_plan(plan_id)
        self._audit(
            None, "plan.created", actor,
            {"plan_id": plan_id, "code": plan["code"], "name": plan["name"], "is_default": plan["is_default"]},
            target_id=plan_id, client_ip=client_ip,
        )
        if plan["is_default"]:
            self._audit(
                None, "plan.default_changed", actor,
                {"old_default_id": old_default["id"] if old_default is not None else None,
                 "new_default_id": plan_id, "new_default_code": plan["code"]},
                target_id=plan_id, client_ip=client_ip,
            )
        return plan

    def update_plan(
        self, plan_id: str, data: dict[str, Any], actor: dict[str, Any] | None = None, *,
        client_ip: str | None = None,
    ) -> dict[str, Any]:
        payload = validate_plan_payload(data, partial=True)
        stamp = self.store.now_iso()
        info = self._actor(actor)
        with self.store.tx() as connection:
            current = self._plan_or_404(connection, plan_id)
            if current["status"] == "archived":
                raise GovernanceError("plan_archived", "archived plan is read-only", status_code=409)
            if not payload:
                return current
            old_default = connection.execute(
                "SELECT id, code FROM plans WHERE is_default = 1 AND id != ?", (plan_id,)
            ).fetchone()
            if payload.get("is_default") is True and old_default is not None:
                connection.execute("UPDATE plans SET is_default = 0, updated_at = ? WHERE id = ?",
                                   (stamp, old_default["id"]))
            fields: list[str] = []
            values: list[Any] = []
            for key, value in payload.items():
                if key in {"allowed_models", "model_rate_limits"}:
                    value = __import__("json").dumps(value)
                if key == "is_default":
                    value = int(bool(value))
                fields.append(f"{key} = ?")
                values.append(value)
            fields.extend(["updated_at = ?", "updated_by_member_id = ?"])
            values.extend([stamp, info["member_id"], plan_id])
            connection.execute(f"UPDATE plans SET {', '.join(fields)} WHERE id = ?", values)
        updated = self.get_plan(plan_id)
        changed = sorted(payload)
        self._audit(
            None, "plan.updated", actor,
            {"plan_id": plan_id, "code": updated["code"], "changed": changed},
            target_id=plan_id, client_ip=client_ip,
        )
        if "is_default" in payload:
            self._audit(
                None, "plan.default_changed", actor,
                {"old_default_id": old_default["id"] if old_default is not None else None,
                 "new_default_id": plan_id if payload["is_default"] else None,
                 "new_default_code": updated["code"] if payload["is_default"] else None},
                target_id=plan_id, client_ip=client_ip,
            )
        return updated

    def archive_plan(
        self, plan_id: str, actor: dict[str, Any] | None = None, *, client_ip: str | None = None
    ) -> dict[str, Any]:
        stamp = self.store.now_iso()
        info = self._actor(actor)
        with self.store.tx() as connection:
            current = self._plan_or_404(connection, plan_id)
            if current["status"] == "archived":
                return {**current, "duplicate": True}
            if current["is_default"]:
                raise GovernanceError("plan_is_default", "default plan cannot be archived", status_code=409)
            connection.execute(
                "UPDATE plans SET status = 'archived', archived_at = ?, updated_at = ?,"
                " updated_by_member_id = ? WHERE id = ?",
                (stamp, stamp, info["member_id"], plan_id),
            )
        archived = self.get_plan(plan_id)
        self._audit(
            None, "plan.archived", actor, {"plan_id": plan_id, "code": archived["code"]},
            target_id=plan_id, client_ip=client_ip,
        )
        return archived

    def default_plan_id(self) -> str | None:
        with self.store._connect() as connection:
            row = connection.execute(
                "SELECT id FROM plans WHERE status = 'active' AND is_default = 1 LIMIT 1"
            ).fetchone()
        return row["id"] if row is not None else None

    # ---- tenant assignments -------------------------------------------
    def current_plan_payload(self, tenant_id: str) -> dict[str, Any]:
        self._tenant_exists(tenant_id)
        plan, assignment = self.store.current_plan(tenant_id)
        if plan is None or assignment is None:
            return {"tenant_id": tenant_id, "plan": None, "assignment": None, "legacy": True}
        return {"tenant_id": tenant_id, "plan": plan, "assignment": assignment, "legacy": False}

    def assign_plan(
        self, tenant_id: str, plan_id: str | None, actor: dict[str, Any] | None = None,
        *, reason: str = "", client_ip: str | None = None, auto: bool = False,
    ) -> dict[str, Any]:
        self._tenant_exists(tenant_id)
        clean_reason = str(reason or "")
        if len(clean_reason) > 200:
            raise _invalid("reason must be <= 200 characters")
        stamp = self.store.now_iso()
        info = self._actor(actor)
        if plan_id is None:
            closed = False
            previous: dict[str, Any] | None = None
            with self.store.tx() as connection:
                current = connection.execute(
                    "SELECT a.*, p.code AS plan_code, p.name AS plan_name"
                    " FROM tenant_plan_assignments a JOIN plans p ON p.id = a.plan_id"
                    " WHERE a.tenant_id = ? AND a.effective_to IS NULL",
                    (tenant_id,),
                ).fetchone()
                if current is not None:
                    previous = dict(current)
                    connection.execute(
                        "UPDATE tenant_plan_assignments SET effective_to = ? WHERE id = ?",
                        (stamp, current["id"]),
                    )
                    closed = True
            if closed and previous is not None:
                self._audit(
                    tenant_id, "plan.unassigned", actor,
                    {"previous_plan_id": previous["plan_id"], "previous_plan_code": previous["plan_code"],
                     "reason": clean_reason},
                    target_type="tenant", target_id=tenant_id, client_ip=client_ip,
                )
            return {
                "tenant_id": tenant_id, "plan": None, "assignment": None,
                "legacy": True, "duplicate": not closed,
            }
        plan = self.get_plan(plan_id)
        if plan["status"] == "archived":
            raise GovernanceError("plan_not_assignable", "archived plan cannot be assigned", status_code=409)
        with self.store._connect() as connection:
            current = connection.execute(
                "SELECT a.*, p.code AS plan_code, p.name AS plan_name"
                " FROM tenant_plan_assignments a JOIN plans p ON p.id = a.plan_id"
                " WHERE a.tenant_id = ? AND a.effective_to IS NULL",
                (tenant_id,),
            ).fetchone()
        if current is not None and current["plan_id"] == plan_id:
            return {**self.current_plan_payload(tenant_id), "duplicate": True}
        assignment_id = uuid.uuid4().hex
        with self.store.tx() as connection:
            if current is not None:
                connection.execute(
                    "UPDATE tenant_plan_assignments SET effective_to = ? WHERE id = ?",
                    (stamp, current["id"]),
                )
            connection.execute(
                "INSERT INTO tenant_plan_assignments"
                " (id, tenant_id, plan_id, effective_from, effective_to,"
                " assigned_by_member_id, assigned_by_type, assigned_by_label, reason, created_at)"
                " VALUES (?, ?, ?, ?, NULL, ?, ?, ?, ?, ?)",
                (
                    assignment_id, tenant_id, plan_id, stamp, info["member_id"],
                    info["actor_type"], info["actor_label"], clean_reason, stamp,
                ),
            )
        details = {
            "plan_id": plan_id, "plan_code": plan["code"], "reason": clean_reason,
            "previous_plan_id": current["plan_id"] if current is not None else None,
            "auto": bool(auto),
        }
        self._audit(
            tenant_id, "plan.assigned", actor, details,
            target_type="tenant", target_id=tenant_id, client_ip=client_ip, reason=clean_reason or None,
        )
        payload = self.current_plan_payload(tenant_id)
        payload["duplicate"] = False
        return payload

    def history(self, tenant_id: str, limit: int = 50) -> dict[str, Any]:
        self._tenant_exists(tenant_id)
        limit = max(1, min(int(limit), 200))
        with self.store._connect() as connection:
            rows = connection.execute(
                "SELECT a.*, p.code AS plan_code, p.name AS plan_name"
                " FROM tenant_plan_assignments a JOIN plans p ON p.id = a.plan_id"
                " WHERE a.tenant_id = ? ORDER BY a.effective_from DESC, a.rowid DESC LIMIT ?",
                (tenant_id, limit),
            ).fetchall()
        assignments = []
        for row in rows:
            item = dict(row)
            item.pop("rowid", None)
            assignments.append(item)
        return {"tenant_id": tenant_id, "assignments": assignments}

    def on_tenant_created(self, tenant_id: str, actor: dict[str, Any] | None = None) -> None:
        plan_id = self.default_plan_id()
        if not plan_id:
            return
        self.assign_plan(
            tenant_id, plan_id, actor or {"actor_type": "system", "actor_label": "default-plan"},
            reason="default plan", auto=True,
        )
