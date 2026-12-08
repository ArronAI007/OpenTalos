"""Proxy selection per purpose (015 US4).

`global` covers model traffic (named proxies win over the raw URL); `update`
covers release downloads and falls back to the global proxy when unset.
"""

from __future__ import annotations

import json
from collections.abc import Mapping
from typing import Any, Literal

KINDS = ("global", "update")


def _clean(value: Any) -> str | None:
    text = str(value or "").strip()
    if not text or text == "direct":
        return None
    return text


def proxy_for(kind: Literal["global", "update"], settings: Mapping[str, Any]) -> str | None:
    if kind not in KINDS:
        raise ValueError(f"unsupported proxy kind {kind}")
    if kind == "update":
        explicit = _clean(settings.get("update_proxy"))
        if explicit:
            return explicit
    active = _clean(settings.get("active_named_proxy"))
    if active:
        try:
            items = json.loads(settings.get("named_proxies") or "[]")
        except json.JSONDecodeError:
            items = []
        for item in items:
            if isinstance(item, dict) and item.get("name") == active:
                return _clean(item.get("url"))
    return _clean(settings.get("proxy"))
