"""SQLite persistence for provider accounts, models, and control-plane profiles."""

from __future__ import annotations

import datetime
import json
import re
import sqlite3
import uuid
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from model_platform.discovery import ModelDescriptor

_SCHEMA = """
CREATE TABLE IF NOT EXISTS control_provider_accounts (
  id TEXT PRIMARY KEY,
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL,
  provider TEXT NOT NULL,
  name TEXT NOT NULL,
  backend TEXT NOT NULL,
  base_url TEXT,
  api_key TEXT NOT NULL,
  proxy_url TEXT,
  enabled INTEGER NOT NULL DEFAULT 1,
  UNIQUE(provider, name)
);
CREATE TABLE IF NOT EXISTS control_models (
  id TEXT PRIMARY KEY,
  account_id TEXT NOT NULL,
  model_id TEXT NOT NULL,
  display_name TEXT NOT NULL,
  protocol TEXT NOT NULL,
  context_window INTEGER,
  supports_tools INTEGER NOT NULL,
  supports_thinking INTEGER NOT NULL,
  source TEXT NOT NULL,
  fetched_at TEXT NOT NULL,
  UNIQUE(account_id, model_id),
  FOREIGN KEY(account_id) REFERENCES control_provider_accounts(id) ON DELETE CASCADE
);
CREATE TABLE IF NOT EXISTS control_profiles (
  id TEXT PRIMARY KEY,
  name TEXT NOT NULL UNIQUE,
  payload TEXT NOT NULL,
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS control_settings (
  key TEXT PRIMARY KEY,
  value TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS routing_groups (
  id TEXT PRIMARY KEY,
  name TEXT NOT NULL UNIQUE,
  mode TEXT NOT NULL,
  sticky INTEGER NOT NULL DEFAULT 1,
  intent_model TEXT,
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS routing_group_intents (
  id TEXT PRIMARY KEY,
  group_id TEXT NOT NULL,
  name TEXT NOT NULL,
  keywords TEXT NOT NULL,
  target TEXT NOT NULL,
  position INTEGER NOT NULL,
  FOREIGN KEY(group_id) REFERENCES routing_groups(id) ON DELETE CASCADE
);
CREATE TABLE IF NOT EXISTS routing_group_members (
  id TEXT PRIMARY KEY,
  group_id TEXT NOT NULL,
  target TEXT NOT NULL,
  position INTEGER NOT NULL,
  weight REAL NOT NULL DEFAULT 1,
  FOREIGN KEY(group_id) REFERENCES routing_groups(id) ON DELETE CASCADE
);
CREATE TABLE IF NOT EXISTS quota_snapshots (
  id TEXT PRIMARY KEY,
  account_id TEXT NOT NULL,
  window_name TEXT NOT NULL,
  remaining REAL NOT NULL,
  limit_value REAL NOT NULL,
  unit TEXT NOT NULL,
  reset_at TEXT,
  read_at TEXT NOT NULL,
  FOREIGN KEY(account_id) REFERENCES control_provider_accounts(id) ON DELETE CASCADE
);
CREATE TABLE IF NOT EXISTS control_model_prices (
  model_id TEXT PRIMARY KEY,
  input_per_mtok REAL NOT NULL DEFAULT 0,
  output_per_mtok REAL NOT NULL DEFAULT 0,
  cached_per_mtok REAL,
  reasoning_per_mtok REAL,
  updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS usage_alert_settings (
  id INTEGER PRIMARY KEY CHECK (id = 1),
  enabled INTEGER NOT NULL DEFAULT 1,
  daily_cost REAL,
  daily_tokens INTEGER,
  quota_percent REAL,
  webhook_url TEXT,
  channels_json TEXT NOT NULL DEFAULT '{}',
  reset_reminder INTEGER NOT NULL DEFAULT 0,
  task_done_reminder INTEGER NOT NULL DEFAULT 0,
  balance_threshold REAL,
  reset_hours INTEGER NOT NULL DEFAULT 24,
  task_done_delay_minutes INTEGER NOT NULL DEFAULT 0,
  updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS usage_alerts (
  id TEXT PRIMARY KEY,
  dedupe_key TEXT NOT NULL UNIQUE,
  severity TEXT NOT NULL,
  message TEXT NOT NULL,
  created_at TEXT NOT NULL,
  acknowledged_at TEXT
);
CREATE TABLE IF NOT EXISTS otlp_settings (
  id INTEGER PRIMARY KEY CHECK (id = 1),
  enabled INTEGER NOT NULL DEFAULT 0,
  endpoint TEXT,
  headers_json TEXT,
  batch_size INTEGER NOT NULL DEFAULT 100,
  last_export_at TEXT,
  updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS routing_state (
  key TEXT PRIMARY KEY,
  value INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS routing_session_bindings (
  session_key TEXT PRIMARY KEY,
  target TEXT NOT NULL,
  updated_at TEXT NOT NULL
);
"""

_ROUTING_MODES = {"order", "rotate", "usage", "smart", "pace", "weight"}
_GROUP_PREFERENCES = {"none", "free", "cheapest", "fastest"}
_DEFAULT_MODEL_KEYS = {
    "chat": "default_chat_model",
    "embedding": "default_embedding_model",
}
_EMBEDDING_CONFIG_KEY = "embedding_config"
_DEFAULT_EMBEDDING_CONFIG = {
    "max_inputs": 128,
    "max_chars_per_input": 32000,
    "max_total_chars": 256000,
}
_EMBEDDING_CONFIG_BOUNDS = {
    "max_inputs": (1, 1024),
    "max_chars_per_input": (1, 1_000_000),
    "max_total_chars": (1, 4_000_000),
}


class ControlPlaneValidationError(ValueError):
    """Raised when a control-plane value violates its persistence contract."""


class ControlPlaneConflictError(ControlPlaneValidationError):
    """Raised when a control-plane resource already exists."""


class ControlPlaneStore:
    def __init__(self, path: Path) -> None:
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self._connect() as connection:
            connection.executescript(_SCHEMA)
            model_columns = {
                row["name"] for row in connection.execute("PRAGMA table_info(control_models)")
            }
            if "supports_vision" not in model_columns:
                connection.execute(
                    "ALTER TABLE control_models ADD COLUMN supports_vision INTEGER NOT NULL DEFAULT 0"
                )
            if "purpose" not in model_columns:
                connection.execute(
                    "ALTER TABLE control_models ADD COLUMN purpose TEXT NOT NULL DEFAULT 'chat'"
                )
            connection.execute(
                "UPDATE control_models SET purpose = 'embedding'"
                " WHERE protocol = 'openai-embedding' AND purpose != 'embedding'"
            )
            group_columns = {
                row["name"] for row in connection.execute("PRAGMA table_info(routing_groups)")
            }
            if "preference" not in group_columns:
                connection.execute(
                    "ALTER TABLE routing_groups ADD COLUMN preference TEXT NOT NULL DEFAULT 'none'"
                )
            if "purpose" not in group_columns:
                connection.execute(
                    "ALTER TABLE routing_groups ADD COLUMN purpose TEXT NOT NULL DEFAULT 'chat'"
                )
            connection.execute(
                "INSERT OR IGNORE INTO control_settings (key, value) VALUES (?, ?)",
                (_EMBEDDING_CONFIG_KEY, json.dumps(_DEFAULT_EMBEDDING_CONFIG)),
            )
            alert_columns = {
                row["name"]
                for row in connection.execute("PRAGMA table_info(usage_alert_settings)")
            }
            for column, statement in (
                ("channels_json", "ALTER TABLE usage_alert_settings ADD COLUMN channels_json TEXT NOT NULL DEFAULT '{}'"),
                ("reset_reminder", "ALTER TABLE usage_alert_settings ADD COLUMN reset_reminder INTEGER NOT NULL DEFAULT 0"),
                ("task_done_reminder", "ALTER TABLE usage_alert_settings ADD COLUMN task_done_reminder INTEGER NOT NULL DEFAULT 0"),
                ("balance_threshold", "ALTER TABLE usage_alert_settings ADD COLUMN balance_threshold REAL"),
                ("reset_hours", "ALTER TABLE usage_alert_settings ADD COLUMN reset_hours INTEGER NOT NULL DEFAULT 24"),
                ("task_done_delay_minutes", "ALTER TABLE usage_alert_settings ADD COLUMN task_done_delay_minutes INTEGER NOT NULL DEFAULT 0"),
            ):
                if column not in alert_columns:
                    connection.execute(statement)
            connection.execute(
                "INSERT OR IGNORE INTO otlp_settings"
                " (id, enabled, endpoint, headers_json, batch_size, updated_at)"
                " VALUES (1, 0, NULL, NULL, 100, ?)",
                (_now(),),
            )
            connection.execute(
                "INSERT OR IGNORE INTO usage_alert_settings"
                " (id, enabled, daily_cost, daily_tokens, quota_percent, webhook_url, updated_at)"
                " VALUES (1, 1, NULL, NULL, NULL, NULL, ?)",
                (_now(),),
            )

    def create_account(
        self,
        *,
        provider: str,
        name: str,
        backend: str,
        api_key: str,
        base_url: str | None = None,
        proxy_url: str | None = None,
    ) -> dict[str, Any]:
        provider = provider.strip()
        name = name.strip()
        api_key = api_key.strip()
        if not provider or not name or not api_key:
            raise ControlPlaneValidationError("provider, name, and api_key are required")
        if backend not in {
            "openai-compatible",
            "openai-responses",
            "anthropic",
            "gemini",
            "mock",
        } and not backend.startswith("plugin:"):
            raise ControlPlaneValidationError(f"unsupported backend: {backend}")
        base_url = _validated_url(base_url, "base_url")
        proxy_url = _validated_url(proxy_url, "proxy_url", allow_socks=True)
        account_id = uuid.uuid4().hex
        now = _now()
        try:
            with self._connect() as connection:
                connection.execute(
                    "INSERT INTO control_provider_accounts"
                    " (id, created_at, updated_at, provider, name, backend, base_url,"
                    " api_key, proxy_url, enabled)"
                    " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 1)",
                    (
                        account_id,
                        now,
                        now,
                        provider,
                        name,
                        backend,
                        base_url,
                        api_key,
                        proxy_url,
                    ),
                )
        except sqlite3.IntegrityError as error:
            raise ControlPlaneValidationError(
                f"account {provider}/{name} already exists"
            ) from error
        account = self.get_account(account_id)
        if account is None:
            raise RuntimeError("created account could not be read")
        return account

    def list_accounts(self) -> list[dict[str, Any]]:
        with self._connect() as connection:
            rows = connection.execute(
                "SELECT a.*, COUNT(m.id) AS model_count"
                " FROM control_provider_accounts a"
                " LEFT JOIN control_models m ON m.account_id = a.id"
                " GROUP BY a.id"
                " ORDER BY a.created_at DESC, a.rowid DESC"
            ).fetchall()
        return [_account_row(row) for row in rows]

    def export_accounts(self) -> list[dict[str, Any]]:
        """Full account rows including API keys, for encrypted backups only."""
        with self._connect() as connection:
            rows = connection.execute(
                "SELECT * FROM control_provider_accounts ORDER BY created_at"
            ).fetchall()
        return [dict(row) for row in rows]

    def get_account(self, account_id: str) -> dict[str, Any] | None:
        with self._connect() as connection:
            row = connection.execute(
                "SELECT a.*, COUNT(m.id) AS model_count"
                " FROM control_provider_accounts a"
                " LEFT JOIN control_models m ON m.account_id = a.id"
                " WHERE a.id = ?"
                " GROUP BY a.id",
                (account_id,),
            ).fetchone()
        return _account_row(row) if row else None

    def get_account_secret(self, account_id: str) -> dict[str, Any] | None:
        with self._connect() as connection:
            row = connection.execute(
                "SELECT * FROM control_provider_accounts WHERE id = ?", (account_id,)
            ).fetchone()
        return dict(row) if row else None

    def update_account(
        self,
        account_id: str,
        *,
        name: str | None = None,
        base_url: str | None = None,
        api_key: str | None = None,
        proxy_url: str | None = None,
        enabled: bool | None = None,
    ) -> dict[str, Any] | None:
        fields: list[str] = []
        values: list[Any] = []
        for column, value in (
            ("name", name.strip() if name is not None else None),
            ("base_url", _validated_url(base_url, "base_url")),
            ("api_key", api_key.strip() if api_key is not None else None),
            (
                "proxy_url",
                _validated_url(proxy_url, "proxy_url", allow_socks=True),
            ),
            ("enabled", int(enabled) if enabled is not None else None),
        ):
            if value is not None:
                fields.append(f"{column} = ?")
                values.append(value)
        if not fields:
            return self.get_account(account_id)
        fields.append("updated_at = ?")
        values.append(_now())
        values.append(account_id)
        try:
            with self._connect() as connection:
                cursor = connection.execute(
                    f"UPDATE control_provider_accounts SET {', '.join(fields)} WHERE id = ?",
                    values,
                )
                if cursor.rowcount == 0:
                    return None
        except sqlite3.IntegrityError as error:
            raise ControlPlaneValidationError("account name already exists") from error
        return self.get_account(account_id)

    def delete_account(self, account_id: str) -> bool:
        with self._connect() as connection:
            cursor = connection.execute(
                "DELETE FROM control_provider_accounts WHERE id = ?", (account_id,)
            )
            return cursor.rowcount > 0

    def list_model_prices(self) -> list[dict[str, Any]]:
        with self._connect() as connection:
            rows = connection.execute(
                "SELECT * FROM control_model_prices ORDER BY model_id"
            ).fetchall()
        return [dict(row) for row in rows]

    def get_model_price(self, model_id: str) -> dict[str, Any] | None:
        with self._connect() as connection:
            row = connection.execute(
                "SELECT * FROM control_model_prices WHERE model_id = ?", (model_id,)
            ).fetchone()
        return dict(row) if row else None

    def set_model_price(
        self,
        model_id: str,
        *,
        input_per_mtok: float,
        output_per_mtok: float,
        cached_per_mtok: float | None = None,
        reasoning_per_mtok: float | None = None,
    ) -> dict[str, Any]:
        clean = model_id.strip()
        if not clean:
            raise ControlPlaneValidationError("model_id is required")
        for label, value in (
            ("input_per_mtok", input_per_mtok),
            ("output_per_mtok", output_per_mtok),
            ("cached_per_mtok", cached_per_mtok),
            ("reasoning_per_mtok", reasoning_per_mtok),
        ):
            if value is not None and value < 0:
                raise ControlPlaneValidationError(f"{label} must be non-negative")
        now = _now()
        with self._connect() as connection:
            connection.execute(
                "INSERT INTO control_model_prices"
                " (model_id, input_per_mtok, output_per_mtok, cached_per_mtok,"
                " reasoning_per_mtok, updated_at) VALUES (?, ?, ?, ?, ?, ?)"
                " ON CONFLICT(model_id) DO UPDATE SET"
                " input_per_mtok = excluded.input_per_mtok,"
                " output_per_mtok = excluded.output_per_mtok,"
                " cached_per_mtok = excluded.cached_per_mtok,"
                " reasoning_per_mtok = excluded.reasoning_per_mtok,"
                " updated_at = excluded.updated_at",
                (clean, input_per_mtok, output_per_mtok, cached_per_mtok, reasoning_per_mtok, now),
            )
        price = self.get_model_price(clean)
        if price is None:
            raise RuntimeError("saved model price could not be read")
        return price

    def delete_model_price(self, model_id: str) -> bool:
        with self._connect() as connection:
            cursor = connection.execute(
                "DELETE FROM control_model_prices WHERE model_id = ?", (model_id,)
            )
            return cursor.rowcount > 0

    def get_setting(self, key: str) -> str | None:
        with self._connect() as connection:
            row = connection.execute(
                "SELECT value FROM control_settings WHERE key = ?", (key,)
            ).fetchone()
        return str(row["value"]) if row else None

    def set_setting(self, key: str, value: str) -> None:
        with self._connect() as connection:
            connection.execute(
                "INSERT INTO control_settings (key, value) VALUES (?, ?)"
                " ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                (key, value),
            )

    def get_price_currency(self) -> str:
        with self._connect() as connection:
            row = connection.execute(
                "SELECT value FROM control_settings WHERE key = 'price_currency'"
            ).fetchone()
        return str(row["value"]) if row else "USD"

    def set_price_currency(self, currency: str) -> str:
        clean = currency.strip().upper()
        if not re.fullmatch(r"[A-Z]{3}", clean):
            raise ControlPlaneValidationError("currency must be a three-letter code")
        with self._connect() as connection:
            connection.execute(
                "INSERT INTO control_settings (key, value) VALUES ('price_currency', ?)"
                " ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                (clean,),
            )
        return clean

    def replace_models(
        self,
        account_id: str,
        models: list[ModelDescriptor],
    ) -> list[dict[str, Any]]:
        account = self.get_account_secret(account_id)
        if account is None:
            raise ControlPlaneValidationError("account not found")
        now = _now()
        with self._connect() as connection:
            existing = connection.execute(
                "SELECT * FROM control_models WHERE account_id = ?", (account_id,)
            ).fetchall()
            manual = {row["model_id"] for row in existing if row["source"] == "manual"}
            connection.execute(
                "DELETE FROM control_models WHERE account_id = ? AND source != 'manual'",
                (account_id,),
            )
            for model in models:
                if model.model_id in manual:
                    continue
                purpose = _model_purpose(model.purpose, model.protocol)
                protocol = "openai-embedding" if purpose == "embedding" else model.protocol
                if purpose == "embedding" and account["backend"] != "openai-compatible":
                    raise ControlPlaneValidationError(
                        "embedding models require an openai-compatible account"
                    )
                if purpose == "embedding":
                    protocol = "openai-embedding"
                connection.execute(
                    "INSERT INTO control_models"
                    " (id, account_id, model_id, display_name, protocol, context_window,"
                    " supports_tools, supports_thinking, supports_vision, source, fetched_at, purpose)"
                    " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (
                        uuid.uuid4().hex,
                        account_id,
                        model.model_id,
                        model.display_name,
                        protocol,
                        model.context_window,
                        int(model.supports_tools) if purpose != "embedding" else 0,
                        int(model.supports_thinking) if purpose != "embedding" else 0,
                        int(getattr(model, "supports_vision", False)) if purpose != "embedding" else 0,
                        model.source,
                        now,
                        purpose,
                    ),
                )
        return self.list_models(account_id=account_id)

    def add_model(
        self,
        account_id: str,
        *,
        model_id: str,
        purpose: str = "chat",
        display_name: str | None = None,
    ) -> dict[str, Any]:
        account = self.get_account_secret(account_id)
        if account is None:
            raise ControlPlaneValidationError("account not found")
        clean_id = str(model_id or "").strip()
        if not clean_id or len(clean_id) > 200:
            raise ControlPlaneValidationError("model_id must be 1-200 characters")
        clean_name = str(display_name or clean_id).strip()
        if not clean_name or len(clean_name) > 200:
            raise ControlPlaneValidationError("display_name must be 1-200 characters")
        clean_purpose = _model_purpose(purpose, "openai-chat")
        protocol = "openai-embedding" if clean_purpose == "embedding" else "openai-chat"
        if clean_purpose == "embedding" and account["backend"] != "openai-compatible":
            raise ControlPlaneValidationError(
                "embedding models require an openai-compatible account"
            )
        now = _now()
        try:
            with self._connect() as connection:
                connection.execute(
                    "INSERT INTO control_models"
                    " (id, account_id, model_id, display_name, protocol, context_window,"
                    " supports_tools, supports_thinking, supports_vision, source, fetched_at, purpose)"
                    " VALUES (?, ?, ?, ?, ?, NULL, ?, 0, 0, 'manual', ?, ?)",
                    (
                        uuid.uuid4().hex,
                        account_id,
                        clean_id,
                        clean_name,
                        protocol,
                        int(clean_purpose != "embedding"),
                        now,
                        clean_purpose,
                    ),
                )
        except sqlite3.IntegrityError as error:
            raise ControlPlaneConflictError("model already exists for this account") from error
        for model in self.list_models(account_id=account_id):
            if model["model_id"] == clean_id:
                return model
        raise RuntimeError("created model could not be read")

    def update_model(
        self,
        model_row_id: str,
        *,
        purpose: str | None = None,
        display_name: str | None = None,
    ) -> dict[str, Any] | None:
        with self._connect() as connection:
            row = connection.execute(
                "SELECT m.*, a.backend FROM control_models m"
                " JOIN control_provider_accounts a ON a.id = m.account_id WHERE m.id = ?",
                (model_row_id,),
            ).fetchone()
            if row is None:
                return None
            next_purpose = str(purpose).strip() if purpose is not None else _model_purpose(row["purpose"], row["protocol"])
            if next_purpose not in {"chat", "embedding"}:
                raise ControlPlaneValidationError("unsupported model purpose")
            if next_purpose == "embedding" and row["backend"] != "openai-compatible":
                raise ControlPlaneValidationError(
                    "embedding models require an openai-compatible account"
                )
            clean_name = row["display_name"]
            if display_name is not None:
                clean_name = str(display_name).strip()
                if not clean_name or len(clean_name) > 200:
                    raise ControlPlaneValidationError("display_name must be 1-200 characters")
            protocol = row["protocol"]
            supports_tools = int(row["supports_tools"])
            supports_thinking = int(row["supports_thinking"])
            supports_vision = int(row["supports_vision"]) if "supports_vision" in row else 0
            if next_purpose == "embedding":
                protocol = "openai-embedding"
                supports_tools = supports_thinking = supports_vision = 0
            elif protocol == "openai-embedding":
                protocol = "openai-chat"
                supports_tools = 1
            connection.execute(
                "UPDATE control_models SET display_name = ?, protocol = ?, purpose = ?,"
                " supports_tools = ?, supports_thinking = ?, supports_vision = ?, source = 'manual'"
                " WHERE id = ?",
                (
                    clean_name, protocol, next_purpose, supports_tools,
                    supports_thinking, supports_vision, model_row_id,
                ),
            )
        for model in self.list_models(account_id=row["account_id"]):
            if model["id"] == model_row_id:
                return model
        return None

    def get_embedding_config(self) -> dict[str, int]:
        raw = self.get_setting(_EMBEDDING_CONFIG_KEY)
        result = dict(_DEFAULT_EMBEDDING_CONFIG)
        if raw:
            try:
                stored = json.loads(raw)
                if isinstance(stored, dict):
                    for key in result:
                        if key in stored and isinstance(stored[key], int) and not isinstance(stored[key], bool):
                            result[key] = stored[key]
            except (json.JSONDecodeError, TypeError, ValueError):
                pass
        return result

    def update_embedding_config(self, data: dict[str, Any]) -> dict[str, int]:
        if not isinstance(data, dict) or not data:
            raise ControlPlaneValidationError("embedding config update must not be empty")
        unknown = set(data) - set(_EMBEDDING_CONFIG_BOUNDS)
        if unknown:
            raise ControlPlaneValidationError(
                f"unknown embedding config keys: {', '.join(sorted(unknown))}"
            )
        merged = self.get_embedding_config()
        for key, value in data.items():
            if isinstance(value, bool) or not isinstance(value, int):
                raise ControlPlaneValidationError(f"{key} must be an integer")
            low, high = _EMBEDDING_CONFIG_BOUNDS[key]
            if not low <= value <= high:
                raise ControlPlaneValidationError(f"{key} must be between {low} and {high}")
            merged[key] = value
        if merged["max_total_chars"] < merged["max_chars_per_input"]:
            raise ControlPlaneValidationError(
                "max_total_chars must be greater than or equal to max_chars_per_input"
            )
        self.set_setting(_EMBEDDING_CONFIG_KEY, json.dumps(merged))
        return merged

    def list_models(
        self,
        *,
        account_id: str | None = None,
        query: str | None = None,
    ) -> list[dict[str, Any]]:
        clauses: list[str] = []
        values: list[Any] = []
        if account_id is not None:
            clauses.append("m.account_id = ?")
            values.append(account_id)
        if query:
            clauses.append("(m.model_id LIKE ? OR m.display_name LIKE ?)")
            like = f"%{query}%"
            values.extend((like, like))
        where = f" WHERE {' AND '.join(clauses)}" if clauses else ""
        with self._connect() as connection:
            rows = connection.execute(
                "SELECT m.*, a.provider, a.name AS account_name"
                " FROM control_models m"
                " JOIN control_provider_accounts a ON a.id = m.account_id"
                f"{where}"
                " ORDER BY a.name, m.display_name, m.model_id",
                values,
            ).fetchall()
        return [_model_row(row) for row in rows]

    def list_routable_models(self) -> list[dict[str, Any]]:
        """Internal gateway view including plaintext credentials for upstream calls."""

        with self._connect() as connection:
            rows = connection.execute(
                "SELECT a.id AS account_id, a.provider, a.name AS account_name,"
                " a.backend, a.base_url, a.api_key, a.proxy_url,"
                " m.model_id, m.protocol, m.context_window,"
                " m.supports_tools, m.supports_thinking, m.supports_vision, m.purpose"
                " FROM control_provider_accounts a"
                " JOIN control_models m ON m.account_id = a.id"
                " WHERE a.enabled = 1"
                " ORDER BY a.created_at, a.rowid, m.model_id"
            ).fetchall()
        return [dict(row) for row in rows]

    def set_default_model(
        self,
        purpose: str,
        *,
        account_id: str,
        model_id: str,
    ) -> dict[str, Any]:
        key = _DEFAULT_MODEL_KEYS.get(purpose)
        if key is None:
            raise ControlPlaneValidationError(f"unsupported model purpose: {purpose}")
        with self._connect() as connection:
            model = connection.execute(
                "SELECT m.purpose, m.protocol FROM control_provider_accounts a"
                " JOIN control_models m ON m.account_id = a.id"
                " WHERE a.id = ? AND m.model_id = ? AND a.enabled = 1",
                (account_id, model_id),
            ).fetchone()
            if model is None:
                raise ControlPlaneValidationError(
                    "an enabled account must own the selected model"
                )
            if purpose == "embedding" and _model_purpose(model["purpose"], model["protocol"]) != "embedding":
                raise ControlPlaneValidationError(
                    "default embedding model must have embedding purpose"
                )
            connection.execute(
                "INSERT INTO control_settings (key, value) VALUES (?, ?)"
                " ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                (key, json.dumps({"account_id": account_id, "model_id": model_id})),
            )
        selected = self.get_default_model(purpose)
        if selected is None:
            raise RuntimeError("saved default model could not be read")
        return selected

    def get_default_model(self, purpose: str) -> dict[str, Any] | None:
        key = _DEFAULT_MODEL_KEYS.get(purpose)
        if key is None:
            raise ControlPlaneValidationError(f"unsupported model purpose: {purpose}")
        with self._connect() as connection:
            setting = connection.execute(
                "SELECT value FROM control_settings WHERE key = ?", (key,)
            ).fetchone()
            if setting is None:
                return None
            try:
                selected = json.loads(setting["value"])
                account_id = str(selected["account_id"])
                model_id = str(selected["model_id"])
            except (KeyError, TypeError, ValueError, json.JSONDecodeError):
                return None
            row = connection.execute(
                "SELECT a.id AS account_id, a.provider, a.name AS account_name,"
                " a.backend, a.base_url, a.api_key, a.proxy_url,"
                " m.model_id, m.display_name, m.protocol, m.purpose"
                " FROM control_provider_accounts a"
                " JOIN control_models m ON m.account_id = a.id"
                " WHERE a.enabled = 1 AND a.id = ? AND m.model_id = ?",
                (account_id, model_id),
            ).fetchone()
        return dict(row) if row else None

    def clear_default_model(self, purpose: str) -> None:
        key = _DEFAULT_MODEL_KEYS.get(purpose)
        if key is None:
            raise ControlPlaneValidationError(f"unsupported model purpose: {purpose}")
        with self._connect() as connection:
            connection.execute("DELETE FROM control_settings WHERE key = ?", (key,))

    def get_default_chat_model(self) -> dict[str, Any] | None:
        """Return the selected chat model, falling back to the newest account."""

        selected = self.get_default_model("chat")
        if selected is not None:
            return selected
        with self._connect() as connection:
            row = connection.execute(
                "SELECT a.id AS account_id, a.provider, a.name AS account_name,"
                " a.backend, a.base_url, a.api_key, a.proxy_url,"
                " m.model_id, m.display_name, m.protocol, m.purpose"
                " FROM control_provider_accounts a"
                " JOIN control_models m ON m.account_id = a.id"
                " WHERE a.enabled = 1"
                " AND a.backend IN ('openai-compatible', 'openai-responses',"
                " 'anthropic', 'mock')"
                " AND m.protocol IN ('openai-chat', 'anthropic-messages', 'mock')"
                " ORDER BY a.created_at DESC, a.rowid DESC, m.rowid ASC"
                " LIMIT 1"
            ).fetchone()
        return dict(row) if row else None

    def get_default_embedding_model(self) -> dict[str, Any] | None:
        return self.get_default_model("embedding")

    def list_default_models(self) -> dict[str, dict[str, Any] | None]:
        chat = _public_default_model(self.get_default_chat_model())
        if chat is not None:
            chat["selection"] = (
                "manual" if self.get_default_model("chat") is not None else "automatic"
            )
        embedding = _public_default_model(self.get_default_embedding_model())
        if embedding is not None:
            embedding["selection"] = "manual"
        return {
            "chat": chat,
            "embedding": embedding,
        }

    def import_legacy_configs(self, configs: list[dict[str, Any]]) -> int:
        imported = 0
        for config in configs:
            purpose = config.get("purpose")
            if purpose not in _DEFAULT_MODEL_KEYS:
                continue
            backend = config.get("backend") or "openai-compatible"
            account_name = str(config["name"])
            if purpose == "embedding":
                account_name = f"{account_name} (Embedding)"
            try:
                account = self.create_account(
                    provider=backend,
                    name=account_name,
                    backend=backend,
                    base_url=config.get("base_url"),
                    api_key=config["api_key"],
                    proxy_url=None,
                )
            except ControlPlaneValidationError:
                continue
            self.replace_models(
                account["id"],
                [
                    ModelDescriptor(
                        model_id=config["model_name"],
                        display_name=config["model_name"],
                        protocol=(
                            "anthropic-messages"
                            if purpose == "chat" and backend == "anthropic"
                            else "openai-embedding"
                            if purpose == "embedding"
                            else "openai-chat"
                        ),
                        context_window=None,
                        supports_tools=purpose == "chat",
                        supports_thinking=False,
                        source="legacy",
                    )
                ],
            )
            if config.get("active"):
                self.set_default_model(
                    purpose,
                    account_id=account["id"],
                    model_id=config["model_name"],
                )
            imported += 1
        return imported

    def list_legacy_configs(self) -> list[dict[str, Any]]:
        """Read legacy chat and embedding rows for one-time migration."""

        with self._connect() as connection:
            table = connection.execute(
                "SELECT 1 FROM sqlite_master WHERE type = 'table'"
                " AND name = 'provider_configs'"
            ).fetchone()
            if table is None:
                return []
            rows = connection.execute(
                "SELECT * FROM provider_configs"
                " ORDER BY created_at DESC, rowid DESC"
            ).fetchall()
        return [dict(row) for row in rows]

    def save_profile(self, name: str, payload: dict[str, Any]) -> dict[str, Any]:
        name = name.strip()
        if not name:
            raise ControlPlaneValidationError("profile name is required")
        now = _now()
        existing = self.get_profile_by_name(name)
        profile_id = existing["id"] if existing is not None else uuid.uuid4().hex
        with self._connect() as connection:
            connection.execute(
                "INSERT INTO control_profiles (id, name, payload, created_at, updated_at)"
                " VALUES (?, ?, ?, ?, ?)"
                " ON CONFLICT(name) DO UPDATE SET payload = excluded.payload,"
                " updated_at = excluded.updated_at",
                (profile_id, name, json.dumps(payload), now, now),
            )
        profile = self.get_profile_by_name(name)
        if profile is None:
            raise RuntimeError("saved profile could not be read")
        return profile

    def get_profile_by_name(self, name: str) -> dict[str, Any] | None:
        with self._connect() as connection:
            row = connection.execute(
                "SELECT * FROM control_profiles WHERE name = ?", (name,)
            ).fetchone()
        return _profile_row(row) if row else None

    def list_profiles(self) -> list[dict[str, Any]]:
        with self._connect() as connection:
            rows = connection.execute(
                "SELECT * FROM control_profiles ORDER BY updated_at DESC, rowid DESC"
            ).fetchall()
        return [_profile_row(row) for row in rows]

    def delete_profile(self, profile_id: str) -> bool:
        with self._connect() as connection:
            cursor = connection.execute(
                "DELETE FROM control_profiles WHERE id = ?", (profile_id,)
            )
            return cursor.rowcount > 0

    def create_routing_group(
        self,
        *,
        name: str,
        mode: str,
        members: list[dict[str, Any]],
        sticky: bool = True,
        intent_model: str | None = None,
        preference: str = "none",
        purpose: str = "chat",
    ) -> dict[str, Any]:
        self._validate_routing_group(name, mode, members, purpose=purpose)
        if preference not in _GROUP_PREFERENCES:
            raise ControlPlaneValidationError(f"unsupported preference: {preference}")
        if purpose == "embedding" and intent_model:
            raise ControlPlaneValidationError("embedding routing groups cannot set intent_model")
        group_id = uuid.uuid4().hex
        now = _now()
        with self._connect() as connection:
            connection.execute(
                "INSERT INTO routing_groups"
                " (id, name, mode, sticky, intent_model, preference, purpose, created_at, updated_at)"
                " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (group_id, name.strip(), mode, int(sticky), intent_model, preference, purpose, now, now),
            )
            self._replace_group_members(connection, group_id, members)
        group = self.get_routing_group(name.strip())
        if group is None:
            raise RuntimeError("created routing group could not be read")
        return group

    def update_routing_group(
        self,
        group_id_or_name: str,
        *,
        mode: str | None = None,
        members: list[dict[str, Any]] | None = None,
        sticky: bool | None = None,
        intent_model: str | None = None,
        preference: str | None = None,
        purpose: str | None = None,
    ) -> dict[str, Any] | None:
        group = self.get_routing_group(group_id_or_name)
        if group is None:
            return None
        next_mode = mode or group["mode"]
        next_members = members or group["members"]
        next_preference = preference or group.get("preference", "none")
        next_purpose = purpose or group.get("purpose", "chat")
        next_intent = group["intent_model"] if intent_model is None else intent_model
        if next_preference not in _GROUP_PREFERENCES:
            raise ControlPlaneValidationError(f"unsupported preference: {next_preference}")
        self._validate_routing_group(group["name"], next_mode, next_members, purpose=next_purpose)
        if next_purpose == "embedding" and next_intent:
            raise ControlPlaneValidationError("embedding routing groups cannot set intent_model")
        fields = ["mode = ?", "sticky = ?", "intent_model = ?", "preference = ?", "purpose = ?", "updated_at = ?"]
        values: list[Any] = [
            next_mode,
            int(group["sticky"] if sticky is None else sticky),
            next_intent,
            next_preference,
            next_purpose,
            _now(),
            group["id"],
        ]
        with self._connect() as connection:
            connection.execute(
                f"UPDATE routing_groups SET {', '.join(fields)} WHERE id = ?",
                values,
            )
            if members is not None:
                self._replace_group_members(connection, group["id"], members)
        return self.get_routing_group(group["id"])

    def get_routing_group(self, group_id_or_name: str) -> dict[str, Any] | None:
        clean = group_id_or_name.removeprefix("group/")
        with self._connect() as connection:
            row = connection.execute(
                "SELECT * FROM routing_groups WHERE id = ? OR name = ?",
                (clean, clean),
            ).fetchone()
            if row is None:
                return None
            members = connection.execute(
                "SELECT target, position, weight FROM routing_group_members"
                " WHERE group_id = ? ORDER BY position",
                (row["id"],),
            ).fetchall()
            intents = connection.execute(
                "SELECT id, name, keywords, target, position FROM routing_group_intents"
                " WHERE group_id = ? ORDER BY position",
                (row["id"],),
            ).fetchall()
        return {
            "id": row["id"],
            "name": row["name"],
            "mode": row["mode"],
            "sticky": bool(row["sticky"]),
            "preference": row["preference"] if "preference" in row.keys() else "none",  # noqa: SIM118
            "purpose": row["purpose"] if "purpose" in row.keys() else "chat",  # noqa: SIM118
            "intent_model": row["intent_model"],
            "created_at": row["created_at"],
            "updated_at": row["updated_at"],
            "intents": [
                {
                    "id": intent["id"],
                    "name": intent["name"],
                    "keywords": intent["keywords"],
                    "target": intent["target"],
                    "position": intent["position"],
                }
                for intent in intents
            ],
            "members": [
                {
                    "target": member["target"],
                    "position": member["position"],
                    "weight": member["weight"],
                }
                for member in members
            ],
        }

    def list_routing_groups(self) -> list[dict[str, Any]]:
        with self._connect() as connection:
            rows = connection.execute(
                "SELECT id FROM routing_groups ORDER BY created_at DESC, rowid DESC"
            ).fetchall()
        return [
            group
            for row in rows
            if (group := self.get_routing_group(row["id"])) is not None
        ]

    def add_routing_intent(
        self,
        group_id_or_name: str,
        *,
        name: str,
        keywords: str,
        target: str,
    ) -> dict[str, Any] | None:
        group = self.get_routing_group(group_id_or_name)
        if group is None:
            return None
        if group.get("purpose", "chat") == "embedding":
            raise ControlPlaneValidationError("embedding routing groups cannot have intents")
        clean_name = name.strip()
        clean_keywords = ",".join(
            part.strip().lower()
            for part in keywords.replace("，", ",").split(",")
            if part.strip()
        )
        if not clean_name or not clean_keywords or not target.strip():
            raise ControlPlaneValidationError("intent name, keywords and target are required")
        position = max((item["position"] for item in group["intents"]), default=-1) + 1
        intent_id = uuid.uuid4().hex
        with self._connect() as connection:
            connection.execute(
                "INSERT INTO routing_group_intents"
                " (id, group_id, name, keywords, target, position)"
                " VALUES (?, ?, ?, ?, ?, ?)",
                (intent_id, group["id"], clean_name, clean_keywords, target.strip(), position),
            )
        return self.get_routing_group(group["id"])

    def delete_routing_intent(
        self, group_id_or_name: str, intent_id: str
    ) -> dict[str, Any] | None:
        group = self.get_routing_group(group_id_or_name)
        if group is None:
            return None
        with self._connect() as connection:
            connection.execute(
                "DELETE FROM routing_group_intents WHERE id = ? AND group_id = ?",
                (intent_id, group["id"]),
            )
        return self.get_routing_group(group["id"])

    def delete_routing_group(self, group_id_or_name: str) -> bool:
        group = self.get_routing_group(group_id_or_name)
        if group is None:
            return False
        with self._connect() as connection:
            cursor = connection.execute(
                "DELETE FROM routing_groups WHERE id = ?", (group["id"],)
            )
            return cursor.rowcount > 0

    def record_quota_snapshot(
        self,
        account_id: str,
        *,
        window_name: str,
        remaining: float,
        limit_value: float,
        unit: str,
        reset_at: str | None,
    ) -> dict[str, Any]:
        if self.get_account(account_id) is None:
            raise ControlPlaneValidationError("account not found")
        snapshot_id = uuid.uuid4().hex
        read_at = _now()
        with self._connect() as connection:
            connection.execute(
                "INSERT INTO quota_snapshots"
                " (id, account_id, window_name, remaining, limit_value, unit, reset_at, read_at)"
                " VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    snapshot_id,
                    account_id,
                    window_name,
                    remaining,
                    limit_value,
                    unit,
                    reset_at,
                    read_at,
                ),
            )
            row = connection.execute(
                "SELECT * FROM quota_snapshots WHERE id = ?", (snapshot_id,)
            ).fetchone()
        return dict(row)

    def latest_quota_snapshots(
        self,
        account_id: str | None = None,
    ) -> list[dict[str, Any]]:
        where = "WHERE q.account_id = ?" if account_id else ""
        values = [account_id] if account_id else []
        with self._connect() as connection:
            rows = connection.execute(
                "SELECT q.* FROM quota_snapshots q"
                " JOIN ("
                "   SELECT account_id, window_name, MAX(read_at) AS read_at"
                "   FROM quota_snapshots GROUP BY account_id, window_name"
                " ) latest ON latest.account_id = q.account_id"
                " AND latest.window_name = q.window_name"
                " AND latest.read_at = q.read_at"
                f" {where}"
                " ORDER BY q.account_id, q.window_name",
                values,
            ).fetchall()
        return [dict(row) for row in rows]

    def list_quota_history(
        self,
        *,
        account_id: str | None = None,
        window_name: str | None = None,
        limit: int = 200,
    ) -> list[dict[str, Any]]:
        clauses: list[str] = []
        values: list[Any] = []
        if account_id:
            clauses.append("account_id = ?")
            values.append(account_id)
        if window_name:
            clauses.append("window_name = ?")
            values.append(window_name)
        where = f" WHERE {' AND '.join(clauses)}" if clauses else ""
        values.append(max(1, min(limit, 1000)))
        with self._connect() as connection:
            rows = connection.execute(
                "SELECT * FROM quota_snapshots"
                f"{where} ORDER BY read_at DESC, rowid DESC LIMIT ?",
                values,
            ).fetchall()
        return [dict(row) for row in rows]

    def get_otlp_settings(self) -> dict[str, Any]:
        with self._connect() as connection:
            row = connection.execute(
                "SELECT * FROM otlp_settings WHERE id = 1"
            ).fetchone()
        return dict(row)

    def update_otlp_settings(
        self,
        *,
        enabled: bool | None = None,
        endpoint: str | None = None,
        headers_json: str | None = None,
        batch_size: int | None = None,
    ) -> dict[str, Any]:
        fields: list[str] = []
        values: list[Any] = []
        if enabled is not None:
            fields.append("enabled = ?")
            values.append(int(enabled))
        for column, value in (
            ("endpoint", endpoint),
            ("headers_json", headers_json),
            ("batch_size", batch_size),
        ):
            if value is not None:
                fields.append(f"{column} = ?")
                values.append(value)
        if fields:
            fields.append("updated_at = ?")
            values.append(_now())
            with self._connect() as connection:
                connection.execute(
                    f"UPDATE otlp_settings SET {', '.join(fields)} WHERE id = 1",
                    values,
                )
        return self.get_otlp_settings()

    def mark_otlp_exported(self, exported_at: str) -> None:
        with self._connect() as connection:
            connection.execute(
                "UPDATE otlp_settings SET last_export_at = ?, updated_at = ? WHERE id = 1",
                (exported_at, _now()),
            )

    def get_alert_settings(self) -> dict[str, Any]:
        with self._connect() as connection:
            row = connection.execute(
                "SELECT * FROM usage_alert_settings WHERE id = 1"
            ).fetchone()
        return dict(row)

    def update_alert_settings(
        self,
        *,
        enabled: bool | None = None,
        daily_cost: float | None = None,
        daily_tokens: int | None = None,
        quota_percent: float | None = None,
        webhook_url: str | None = None,
        channels_json: str | None = None,
        reset_reminder: bool | None = None,
        task_done_reminder: bool | None = None,
        balance_threshold: float | None = None,
        reset_hours: int | None = None,
        task_done_delay_minutes: int | None = None,
    ) -> dict[str, Any]:
        fields: list[str] = []
        values: list[Any] = []
        if enabled is not None:
            fields.append("enabled = ?")
            values.append(int(enabled))
        for column, value in (
            ("daily_cost", daily_cost),
            ("daily_tokens", daily_tokens),
            ("quota_percent", quota_percent),
            ("webhook_url", webhook_url),
            ("channels_json", channels_json),
            ("balance_threshold", balance_threshold),
            ("reset_hours", reset_hours),
            ("task_done_delay_minutes", task_done_delay_minutes),
        ):
            if value is not None:
                fields.append(f"{column} = ?")
                values.append(value)
        if reset_reminder is not None:
            fields.append("reset_reminder = ?")
            values.append(int(reset_reminder))
        if task_done_reminder is not None:
            fields.append("task_done_reminder = ?")
            values.append(int(task_done_reminder))
        if fields:
            fields.append("updated_at = ?")
            values.append(_now())
            with self._connect() as connection:
                connection.execute(
                    f"UPDATE usage_alert_settings SET {', '.join(fields)} WHERE id = 1",
                    values,
                )
        return self.get_alert_settings()

    def create_usage_alert(
        self,
        *,
        dedupe_key: str,
        severity: str,
        message: str,
    ) -> dict[str, Any] | None:
        alert_id = uuid.uuid4().hex
        now = _now()
        with self._connect() as connection:
            cursor = connection.execute(
                "INSERT OR IGNORE INTO usage_alerts"
                " (id, dedupe_key, severity, message, created_at)"
                " VALUES (?, ?, ?, ?, ?)",
                (alert_id, dedupe_key, severity, message, now),
            )
            if cursor.rowcount == 0:
                return None
            row = connection.execute(
                "SELECT * FROM usage_alerts WHERE id = ?", (alert_id,)
            ).fetchone()
        return dict(row)

    def list_usage_alerts(self, *, limit: int = 50) -> list[dict[str, Any]]:
        with self._connect() as connection:
            rows = connection.execute(
                "SELECT * FROM usage_alerts ORDER BY created_at DESC, rowid DESC LIMIT ?",
                (max(1, min(limit, 500)),),
            ).fetchall()
        return [dict(row) for row in rows]

    def acknowledge_usage_alert(self, alert_id: str) -> bool:
        with self._connect() as connection:
            cursor = connection.execute(
                "UPDATE usage_alerts SET acknowledged_at = ?"
                " WHERE id = ? AND acknowledged_at IS NULL",
                (_now(), alert_id),
            )
        return cursor.rowcount > 0

    def next_routing_counter(self, key: str) -> int:
        with self._connect() as connection:
            connection.execute(
                "INSERT INTO routing_state (key, value) VALUES (?, 1)"
                " ON CONFLICT(key) DO UPDATE SET value = value + 1",
                (key,),
            )
            row = connection.execute(
                "SELECT value FROM routing_state WHERE key = ?", (key,)
            ).fetchone()
        return int(row["value"])

    def get_session_binding(self, session_key: str) -> str | None:
        with self._connect() as connection:
            row = connection.execute(
                "SELECT target FROM routing_session_bindings WHERE session_key = ?",
                (session_key,),
            ).fetchone()
        return row["target"] if row else None

    def set_session_binding(self, session_key: str, target: str) -> None:
        with self._connect() as connection:
            connection.execute(
                "INSERT INTO routing_session_bindings (session_key, target, updated_at)"
                " VALUES (?, ?, ?)"
                " ON CONFLICT(session_key) DO UPDATE SET"
                " target = excluded.target, updated_at = excluded.updated_at",
                (session_key, target, _now()),
            )

    @staticmethod
    def _replace_group_members(
        connection: sqlite3.Connection,
        group_id: str,
        members: list[dict[str, Any]],
    ) -> None:
        connection.execute(
            "DELETE FROM routing_group_members WHERE group_id = ?", (group_id,)
        )
        for position, member in enumerate(members):
            connection.execute(
                "INSERT INTO routing_group_members"
                " (id, group_id, target, position, weight) VALUES (?, ?, ?, ?, ?)",
                (
                    uuid.uuid4().hex,
                    group_id,
                    str(member["target"]).strip(),
                    position,
                    float(member.get("weight", 1)),
                ),
            )

    def _validate_routing_group(
        self,
        name: str,
        mode: str,
        members: list[dict[str, Any]],
        *,
        purpose: str = "chat",
    ) -> None:
        if not name.strip():
            raise ControlPlaneValidationError("routing group name is required")
        if mode not in _ROUTING_MODES:
            raise ControlPlaneValidationError(f"unsupported routing mode: {mode}")
        if purpose not in {"chat", "embedding"}:
            raise ControlPlaneValidationError(f"unsupported routing purpose: {purpose}")
        if not members:
            raise ControlPlaneValidationError("routing group needs at least one member")
        known_models = self.list_models()
        for member in members:
            target = str(member.get("target", "")).strip()
            if not target:
                raise ControlPlaneValidationError("routing member target is required")
            if float(member.get("weight", 1)) <= 0:
                raise ControlPlaneValidationError("routing member weight must be positive")
            if target.startswith("group/"):
                nested = self.get_routing_group(target.removeprefix("group/"))
                if nested is not None and nested.get("purpose", "chat") != purpose:
                    raise ControlPlaneValidationError(
                        "routing group purpose mismatch"
                    )
                continue
            matches = [
                model for model in known_models
                if target in {
                    f"{model['provider']}/{model['account_name']}/{model['model_id']}",
                    f"{model['provider']}/{model['model_id']}",
                    model["model_id"],
                }
            ]
            if any(model.get("purpose", "chat") != purpose for model in matches):
                raise ControlPlaneValidationError(
                    f"routing group {purpose} target has incompatible purpose: {target}"
                )

    def _connect(self) -> sqlite3.Connection:
        connection = sqlite3.connect(self.path)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys = ON")
        return connection


def _account_row(row: sqlite3.Row) -> dict[str, Any]:
    return {
        "id": row["id"],
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
        "provider": row["provider"],
        "name": row["name"],
        "backend": row["backend"],
        "base_url": row["base_url"],
        "api_key_masked": _mask_key(row["api_key"]),
        "proxy_url": row["proxy_url"],
        "enabled": bool(row["enabled"]),
        "model_count": int(row["model_count"]),
    }


def _public_default_model(model: dict[str, Any] | None) -> dict[str, Any] | None:
    if model is None:
        return None
    return {key: value for key, value in model.items() if key != "api_key"}


def _model_purpose(purpose: str | None, protocol: str | None) -> str:
    if purpose in {"chat", "embedding"}:
        return purpose
    return "embedding" if protocol == "openai-embedding" else "chat"


def _model_row(row: sqlite3.Row) -> dict[str, Any]:
    protocol = row["protocol"]
    return {
        "id": row["id"],
        "account_id": row["account_id"],
        "provider": row["provider"],
        "account_name": row["account_name"],
        "model_id": row["model_id"],
        "display_name": row["display_name"],
        "protocol": protocol,
        "purpose": _model_purpose(row["purpose"] if "purpose" in row.keys() else None, protocol),  # noqa: SIM118
        "context_window": row["context_window"],
        "supports_tools": bool(row["supports_tools"]),
        "supports_thinking": bool(row["supports_thinking"]),
        "supports_vision": bool(row["supports_vision"]) if "supports_vision" in row.keys() else False,
        "source": row["source"],
        "fetched_at": row["fetched_at"],
    }


def _profile_row(row: sqlite3.Row) -> dict[str, Any]:
    return {
        "id": row["id"],
        "name": row["name"],
        "payload": json.loads(row["payload"]),
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
    }


def _mask_key(api_key: str) -> str:
    if len(api_key) <= 4:
        return "****"
    return "*" * (len(api_key) - 4) + api_key[-4:]


def _validated_url(
    value: str | None,
    field: str,
    *,
    allow_socks: bool = False,
) -> str | None:
    if value is None or value == "":
        return None
    parsed = urlparse(value)
    schemes = {"http", "https"}
    if allow_socks:
        schemes.update({"socks5", "socks5h"})
    if parsed.scheme not in schemes or not parsed.netloc:
        raise ControlPlaneValidationError(f"{field} must be an HTTP(S) URL")
    return value.rstrip("/")


def _now() -> str:
    return datetime.datetime.now().strftime("%Y-%m-%dT%H:%M:%S.%f")
