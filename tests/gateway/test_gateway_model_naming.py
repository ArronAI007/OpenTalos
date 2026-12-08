"""Gateway model ids follow the naming settings (015 T040)."""

from __future__ import annotations

from pathlib import Path

from gateway.service import GatewayService
from model_platform.app_settings import AppSettingsStore
from model_platform.control_plane import ControlPlaneStore
from model_platform.discovery import ModelDescriptor


def _gateway(tmp_path: Path) -> tuple[GatewayService, AppSettingsStore]:
    store = ControlPlaneStore(tmp_path / "chat.db")
    account = store.create_account(
        provider="openai", name="main", backend="openai-compatible", api_key="sk-test"
    )
    store.replace_models(
        account["id"],
        [
            ModelDescriptor(
                model_id="gpt-4o",
                display_name="GPT-4o",
                protocol="openai-chat",
                context_window=128000,
                supports_tools=True,
                supports_thinking=False,
                source="manual",
            )
        ],
    )
    return GatewayService(store), AppSettingsStore(store)


def test_model_ids_include_provider_when_configured(tmp_path: Path) -> None:
    gateway, settings = _gateway(tmp_path)
    settings.update({"provider_in_model_names": True})
    assert [model["id"] for model in gateway.models()] == ["openai/gpt-4o"]


def test_bare_model_ids_strip_the_provider(tmp_path: Path) -> None:
    gateway, settings = _gateway(tmp_path)
    settings.update({"provider_in_model_names": True, "bare_model_ids": True})
    model = gateway.models()[0]
    assert model["id"] == "gpt-4o"
    assert model["owned_by"] == "openai"
