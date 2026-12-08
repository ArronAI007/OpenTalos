"""Model display naming shared by the gateway, Agent config, and the web UI (015 US3)."""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from typing import Any


def display_name(provider: str, model_id: str, settings: Mapping[str, Any]) -> str:
    if settings.get("bare_model_ids"):
        return model_id
    if settings.get("provider_in_model_names") and provider:
        return f"{provider}/{model_id}"
    return model_id


def sort_models(
    items: Iterable[Mapping[str, Any]], settings: Mapping[str, Any]
) -> list[dict[str, Any]]:
    rows = [dict(item) for item in items]
    if settings.get("provider_first"):
        rows.sort(key=lambda item: (str(item["provider"]).lower(), str(item["model_id"]).lower()))
    else:
        rows.sort(key=lambda item: (str(item["model_id"]).lower(), str(item["provider"]).lower()))
    return rows


def configured_model_id(model: str, settings: Mapping[str, Any]) -> str:
    """Agent configs use the bare id when the user asks for bare model names."""
    if settings.get("bare_model_ids") and "/" in model:
        return model.split("/", 1)[1]
    return model
