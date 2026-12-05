"""Import provider configurations from common local tools."""

from __future__ import annotations

import json
import tomllib
from typing import Any


class ImportError(ValueError):
    pass


def preview_import(source: str, content: str) -> list[dict[str, Any]]:
    if source == "claude":
        return _claude(content)
    if source == "codex":
        return _codex(content)
    if source in {"ccswitch", "alma"}:
        return _generic_json(content, source)
    raise ImportError(f"unsupported import source: {source}")


def _claude(content: str) -> list[dict[str, Any]]:
    payload = json.loads(content)
    env = payload.get("env") if isinstance(payload, dict) else None
    if not isinstance(env, dict):
        raise ImportError("Claude settings must contain env")
    base_url = env.get("ANTHROPIC_BASE_URL")
    api_key = env.get("ANTHROPIC_AUTH_TOKEN") or env.get("ANTHROPIC_API_KEY")
    if not base_url or not api_key:
        raise ImportError("Claude env must contain ANTHROPIC_BASE_URL and an API key")
    return [
        {
            "provider": "anthropic",
            "name": "Claude Code",
            "backend": "anthropic",
            "base_url": base_url,
            "api_key": api_key,
            "models": [],
        }
    ]


def _codex(content: str) -> list[dict[str, Any]]:
    payload = tomllib.loads(content)
    providers = payload.get("model_providers")
    if not isinstance(providers, dict):
        raise ImportError("Codex config must contain model_providers")
    result = []
    for key, item in providers.items():
        if not isinstance(item, dict):
            continue
        base_url = item.get("base_url")
        if not base_url:
            continue
        api_key = item.get("api_key") or item.get("experimental_bearer_token")
        result.append(
            {
                "provider": str(item.get("name") or key),
                "name": str(item.get("name") or key),
                "backend": "openai-compatible",
                "base_url": str(base_url),
                "api_key": str(api_key or ""),
                "models": [],
            }
        )
    return result


def _generic_json(content: str, source: str) -> list[dict[str, Any]]:
    payload = json.loads(content)
    items = payload.get("providers") if isinstance(payload, dict) else payload
    if isinstance(items, dict):
        items = [{"name": key, **value} for key, value in items.items()]
    if not isinstance(items, list):
        raise ImportError(f"{source} import must contain a provider list")
    result = []
    for item in items:
        if not isinstance(item, dict):
            continue
        base_url = item.get("base_url") or item.get("baseUrl") or item.get("url")
        if not base_url:
            continue
        name = item.get("name") or item.get("id") or "imported"
        result.append(
            {
                "provider": str(item.get("provider") or name),
                "name": str(name),
                "backend": str(item.get("backend") or "openai-compatible"),
                "base_url": str(base_url),
                "api_key": str(item.get("api_key") or item.get("apiKey") or ""),
                "models": item.get("models") or [],
            }
        )
    return result
