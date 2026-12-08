"""Reply style prompt suffix (015 US3)."""

from __future__ import annotations

_SUFFIXES = {
    "concise": "回答保持简洁：先给结论，再列必要步骤，避免重复和客套。",
    "detailed": "回答可以更详细：解释关键取舍与验证步骤，但不要重复用户已知的信息。",
}


def reply_style_suffix(style: str | None) -> str:
    return _SUFFIXES.get(style or "balanced", "")
