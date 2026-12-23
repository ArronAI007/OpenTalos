"""Resolve gateway model identifiers to enabled provider accounts."""

from __future__ import annotations

from dataclasses import dataclass
from fnmatch import fnmatch

from model_platform.app_settings import AppSettingsStore
from model_platform.control_plane import ControlPlaneStore


class ModelResolutionError(ValueError):
    """Raised when a requested model cannot be mapped to one eligible account."""

    def __init__(
        self,
        message: str,
        *,
        failure_class: str | None = None,
        status_code: int | None = None,
    ) -> None:
        super().__init__(message)
        self.failure_class = failure_class
        self.status_code = status_code


@dataclass(frozen=True)
class ResolvedModel:
    account_id: str
    provider: str
    account_name: str
    backend: str
    base_url: str | None
    api_key: str
    proxy_url: str | None
    model_id: str
    protocol: str
    context_window: int | None = None
    supports_tools: bool = True
    supports_thinking: bool = False
    supports_vision: bool = False
    purpose: str = "chat"


class ModelResolver:
    def __init__(self, store: ControlPlaneStore) -> None:
        self.store = store
        self.settings = AppSettingsStore(store)

    def resolve(self, requested_model: str) -> ResolvedModel:
        candidates = self.candidates(requested_model)
        if len(candidates) > 1 and "/" not in requested_model:
            raise ModelResolutionError(
                f"model {requested_model!r} is ambiguous; use provider/account/model"
            )
        return candidates[0]

    def candidates(
        self, requested_model: str, *, purpose: str | None = None
    ) -> list[ResolvedModel]:
        requested = requested_model.strip()
        if not requested:
            raise ModelResolutionError("model is required")
        records = self.store.list_routable_models()
        patterns = [
            pattern.strip()
            for pattern in str(self.settings.get().get("disabled_models") or "").split(",")
            if pattern.strip()
        ]
        if patterns:
            records = [
                row
                for row in records
                if not any(
                    fnmatch(row["model_id"], pattern)
                    or fnmatch(f"{row['provider']}/{row['model_id']}", pattern)
                    for pattern in patterns
                )
            ]
        if not records:
            raise ModelResolutionError("no enabled account has discovered models")

        all_account = [
            row for row in records
            if f"{row['provider']}/{row['account_name']}/{row['model_id']}" == requested
        ]
        all_provider = [
            row for row in records
            if f"{row['provider']}/{row['model_id']}" == requested
        ]
        all_bare = [row for row in records if row["model_id"] == requested]
        matches = all_account or all_provider or all_bare
        if matches:
            wanted = purpose or "chat"
            if purpose is None:
                return [self._resolved(row) for row in matches]
            filtered = [row for row in matches if _row_purpose(row) == wanted]
            if filtered:
                return [self._resolved(row) for row in filtered]
            raise ModelResolutionError(
                f"model purpose mismatch for {requested!r}",
                failure_class="invalid_request",
                status_code=400,
            )

        if "/" in requested and purpose in (None, "chat"):
            provider, model_id = requested.split("/", 1)
            if any(
                fnmatch(model_id, pattern) or fnmatch(f"{provider}/{model_id}", pattern)
                for pattern in patterns
            ):
                raise ModelResolutionError(
                    f"no enabled account can serve model {requested!r}"
                )
            provider_accounts = (
                [row for row in records if row["provider"] == provider]
                if requested.count("/") == 1
                else []
            )
            chat_accounts = [row for row in provider_accounts if _row_purpose(row) == "chat"]
            if chat_accounts:
                return [
                    ResolvedModel(
                        account_id=chosen["account_id"],
                        provider=chosen["provider"],
                        account_name=chosen["account_name"],
                        backend=chosen["backend"],
                        base_url=chosen["base_url"],
                        api_key=chosen["api_key"],
                        proxy_url=chosen["proxy_url"] or self.settings.effective_proxy(),
                        model_id=model_id,
                        protocol=chosen["protocol"],
                        context_window=chosen.get("context_window"),
                        supports_tools=bool(chosen.get("supports_tools", 1)),
                        supports_thinking=bool(chosen.get("supports_thinking", 0)),
                        supports_vision=bool(chosen.get("supports_vision", 0)),
                        purpose="chat",
                    )
                    for chosen in chat_accounts
                ]
            if provider_accounts:
                raise ModelResolutionError(
                    f"model purpose mismatch for {requested!r}",
                    failure_class="invalid_request",
                    status_code=400,
                )

        raise ModelResolutionError(f"no enabled account can serve model {requested!r}")
    def _resolved(self, row: dict) -> ResolvedModel:
        return _resolved(row, self.settings.effective_proxy())


def _resolved(row: dict, default_proxy: str | None = None) -> ResolvedModel:
    return ResolvedModel(
        account_id=row["account_id"],
        provider=row["provider"],
        account_name=row["account_name"],
        backend=row["backend"],
        base_url=row["base_url"],
        api_key=row["api_key"],
        proxy_url=row["proxy_url"] or default_proxy,
        model_id=row["model_id"],
        protocol=row["protocol"],
        context_window=row.get("context_window"),
        supports_tools=bool(row.get("supports_tools", 1)),
        supports_thinking=bool(row.get("supports_thinking", 0)),
        supports_vision=bool(row.get("supports_vision", 0)),
        purpose=_row_purpose(row),
    )


def _row_purpose(row: dict) -> str:
    purpose = row.get("purpose")
    if purpose in {"chat", "embedding"}:
        return str(purpose)
    return "embedding" if row.get("protocol") == "openai-embedding" else "chat"
