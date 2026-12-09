"""Conservative redaction applied before AgentRL traces are persisted."""

from __future__ import annotations

import hashlib
import json
import re
from typing import Any

from domain import Episode


_ASSIGNMENT = re.compile(
    r"(?i)\b(api[_-]?key|access[_-]?token|auth[_-]?token|token|secret|password)"
    r"(\s*[:=]\s*)([^\s,;\"']+)"
)
_BEARER = re.compile(r"(?i)\bBearer\s+[A-Za-z0-9._~+/=-]+")
_URL_USERINFO = re.compile(r"(?i)(https?://)[^/@\s]+@")
_SENSITIVE_KEY = re.compile(
    r"(?i)^(api[_-]?key|access[_-]?token|auth[_-]?token|worker[_-]?token|"
    r"token|secret|password|client[_-]?secret|authorization)$"
)


def redact_text(value: str) -> str:
    value = _ASSIGNMENT.sub(r"\1\2***", value)
    value = _BEARER.sub("Bearer ***", value)
    return _URL_USERINFO.sub(r"\1***@", value)


def redact_value(value: Any) -> Any:
    if isinstance(value, str):
        return redact_text(value)
    if isinstance(value, list):
        return [redact_value(item) for item in value]
    if isinstance(value, dict):
        return {
            key: "***" if _SENSITIVE_KEY.search(str(key)) else redact_value(item)
            for key, item in value.items()
        }
    return value


def serialized_episode(episode: Episode) -> dict[str, Any]:
    value = redact_value(episode.model_dump(mode="json"))
    payload = {
        key: item
        for key, item in value.items()
        if key not in {"created_at", "digest"}
    }
    value["digest"] = hashlib.sha256(
        json.dumps(
            payload,
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
        ).encode("utf-8")
    ).hexdigest()
    return value
