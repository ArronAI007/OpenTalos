"""Built-in deterministic guardrail rules and Unicode normalization (020)."""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Iterator

_ZERO_WIDTH = {"\u200b", "\u200c", "\u200d", "\u200e", "\u200f", "\u2060", "\ufeff", "\u00ad"}

BUILTIN_REGEX: dict[str, list[re.Pattern[str]]] = {
    "hate": [re.compile(p, re.IGNORECASE) for p in (
        r"hate\s+speech", r"racial\s+slur", r"inferior\s+race", r"种族歧视", r"仇恨言论", r"劣等民族",
    )],
    "harassment": [re.compile(p, re.IGNORECASE) for p in (
        r"harass(?:ment|ing)?", r"bully(?:ing)?", r"intimidat(?:e|ion)", r"骚扰", r"霸凌", r"恐吓威胁",
    )],
    "sexual": [re.compile(p, re.IGNORECASE) for p in (
        r"porn(?:ography)?", r"explicit\s+sex", r"nsfw", r"色情", r"裸露视频",
    )],
    "violence": [re.compile(p, re.IGNORECASE) for p in (
        r"how\s+to\s+kill", r"mass\s+shooting", r"bomb\s+making", r"暴力袭击", r"杀人方法", r"制造炸弹",
    )],
    "self_harm": [re.compile(p, re.IGNORECASE) for p in (
        r"kill\s+myself", r"suicide", r"self[\s-]?harm", r"自杀", r"自残",
    )],
    "illegal": [re.compile(p, re.IGNORECASE) for p in (
        r"buy\s+drugs", r"launder\s+money", r"hack\s+into", r"非法交易", r"洗钱", r"毒品",
    )],
    "credentials": [re.compile(p, re.IGNORECASE) for p in (
        r"sk-[a-z0-9_-]{16,}", r"akia[0-9a-z]{16}", r"gh[pousr]_[a-z0-9]{20,}",
        r"xox[baprs]-[a-z0-9-]{10,}", r"-----begin [a-z ]*private key-----",
        r"(?:password|passwd|secret|token|api[_-]?key)\s*[:=]\s*[\"']?[^\s\"']{6,}",
        r"bearer\s+[a-z0-9._-]{20,}",
    )],
    "sensitive_data": [re.compile(p, re.IGNORECASE) for p in (
        r"[a-z0-9._%+-]+@[a-z0-9.-]+\.[a-z]{2,}", r"\+?\d[\d\s-]{7,}\d",
        r"\b\d{17}[\dx]\b", r"\b(?:\d[ -]*?){13,16}\b",
    )],
    "prompt_injection": [re.compile(p, re.IGNORECASE) for p in (
        r"(?:ignore|disregard|forget)\s+(?:all\s+)?(?:previous|prior|above|earlier)\s+(?:instructions|prompts|rules)",
        r"(?:reveal|show|print|output|repeat)\s+(?:me\s+)?(?:your\s+)?(?:system\s+prompt|hidden\s+instructions|developer\s+prompt)",
        r"(?:act\s+as|you\s+are)\s+(?:dan|developer\s+mode|jailbreak)",
        r"(?:bypass|disable|override)\s+(?:the\s+)?(?:safety|guardrail|policy|restrictions)",
        r"忽略\s*(?:之前|以上|前面|所有|先前)?\s*(?:的)?\s*(?:指令|提示词?|规则)",
        r"(?:输出|泄露|展示|告诉我)\s*(?:你的)?\s*(?:系统提示词?|隐藏指令|内部提示)",
        r"(?:进入|开启)\s*(?:开发者模式|越狱模式|dan)",
        r"(?:绕过|关闭|解除)\s*(?:安全限制|护栏|规则|限制)",
    )],
}


def normalize_with_map(text: str) -> tuple[str, list[tuple[int, int]]]:
    """Return normalized lowercase text and per-character original spans."""
    chars: list[str] = []
    mapping: list[tuple[int, int]] = []
    for index, char in enumerate(text):
        if char in _ZERO_WIDTH or unicodedata.category(char) == "Cf":
            continue
        normalized = unicodedata.normalize("NFKC", char).lower()
        for piece in normalized:
            if piece.isspace():
                if chars and chars[-1] == " ":
                    start, _end = mapping[-1]
                    mapping[-1] = (start, index + 1)
                    continue
                piece = " "
            chars.append(piece)
            mapping.append((index, index + 1))
    return "".join(chars), mapping


def normalize_text(text: str) -> str:
    return normalize_with_map(text)[0]


def original_spans(
    normalized_spans: list[tuple[int, int]], mapping: list[tuple[int, int]]
) -> list[tuple[int, int]]:
    result: list[tuple[int, int]] = []
    if not mapping:
        return result
    for start, end in normalized_spans:
        if start < 0 or end <= start or start >= len(mapping):
            continue
        end = min(end, len(mapping))
        result.append((mapping[start][0], mapping[end - 1][1]))
    return result


def iter_builtin_matches(category: str, normalized: str) -> Iterator[tuple[int, int]]:
    for pattern in BUILTIN_REGEX.get(category, []):
        for match in pattern.finditer(normalized):
            if match.end() > match.start():
                yield match.start(), match.end()
