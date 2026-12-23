"""Pure deterministic guardrail engine: extraction, evaluation, redaction (020 US2)."""

from __future__ import annotations

import copy
import fnmatch
import json
import re
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from guardrail_platform.bounds import REDACTION_PREFIX
from guardrail_platform.builtins import (
    iter_builtin_matches,
    normalize_text,
    normalize_with_map,
    original_spans,
)


class EngineTooLarge(RuntimeError):
    pass


class EngineError(RuntimeError):
    pass


@dataclass
class TextEvaluation:
    decision: str = "allow"
    hits: list[dict[str, Any]] = field(default_factory=list)
    warnings: list[dict[str, Any]] = field(default_factory=list)
    redacted_text: str = ""


def _stage_active(configured: str, stage: str) -> bool:
    return configured == "both" or configured == stage


def _model_active(patterns: list[str], model: str | None) -> bool:
    if not patterns:
        return True
    if not model:
        return False
    return any(fnmatch.fnmatchcase(model, pattern) for pattern in patterns)


def _protected_spans(normalized: str, allowlist: list[str]) -> list[tuple[int, int]]:
    spans: list[tuple[int, int]] = []
    for phrase in allowlist:
        needle = normalize_text(phrase)
        if not needle:
            continue
        start = 0
        while True:
            index = normalized.find(needle, start)
            if index < 0:
                break
            spans.append((index, index + len(needle)))
            start = index + max(1, len(needle))
    return spans


def _overlaps(span: tuple[int, int], protected: list[tuple[int, int]]) -> bool:
    start, end = span
    return any(start < p_end and p_start < end for p_start, p_end in protected)


def _literal_matches(normalized: str, patterns: list[str]) -> list[tuple[int, int]]:
    spans: list[tuple[int, int]] = []
    for pattern in patterns:
        needle = normalize_text(pattern)
        if not needle:
            continue
        start = 0
        while True:
            index = normalized.find(needle, start)
            if index < 0:
                break
            spans.append((index, index + len(needle)))
            start = index + max(1, len(needle))
    return spans


def _regex_matches(normalized: str, patterns: list[str]) -> list[tuple[int, int]]:
    spans: list[tuple[int, int]] = []
    for pattern in patterns:
        try:
            compiled = re.compile(pattern, re.IGNORECASE)
        except re.error as error:
            raise EngineError(f"invalid regex: {error}") from error
        for match in compiled.finditer(normalized):
            if match.end() > match.start():
                spans.append((match.start(), match.end()))
    return spans


def apply_redactions(text: str, spans: list[tuple[int, int, str]]) -> str:
    if not spans:
        return text
    ordered = sorted(spans, key=lambda item: (item[0], item[1]))
    merged: list[list[Any]] = []
    for start, end, category in ordered:
        start = max(start, 0)
        end = min(end, len(text))
        if end <= start:
            continue
        if merged and start <= merged[-1][1]:
            merged[-1][1] = max(merged[-1][1], end)
            continue
        merged.append([start, end, category])
    pieces: list[str] = []
    cursor = 0
    for start, end, category in merged:
        pieces.append(text[cursor:start])
        pieces.append(f"{REDACTION_PREFIX}{category}]")
        cursor = end
    pieces.append(text[cursor:])
    return "".join(pieces)


def evaluate_text(
    text: str, policies: list[dict[str, Any]], *, stage: str = "request",
    model: str | None = None, max_scan_chars: int = 200000,
) -> TextEvaluation:
    if len(text) > int(max_scan_chars):
        raise EngineTooLarge("guardrail scan limit exceeded")
    normalized, mapping = normalize_with_map(text)
    hits: list[dict[str, Any]] = []
    for policy in policies:
        if not policy.get("enabled", True):
            continue
        if not _stage_active(str(policy.get("stage") or "both"), stage):
            continue
        if not _model_active(policy.get("scope_models") or [], model):
            continue
        protected = _protected_spans(normalized, policy.get("allowlist") or [])
        rules = sorted(
            policy.get("rules") or [],
            key=lambda item: (int(item.get("priority") or 100), str(item.get("created_at") or ""), str(item.get("id") or "")),
        )
        for rule in rules:
            if not rule.get("enabled", True):
                continue
            if not _stage_active(str(rule.get("stage") or "both"), stage):
                continue
            match_type = rule.get("match_type")
            if match_type == "provider":
                continue
            category = rule["category"]
            if match_type == "builtin":
                spans = list(iter_builtin_matches(category, normalized))
                if rule.get("patterns"):
                    spans.extend(_literal_matches(normalized, rule["patterns"]))
            elif match_type == "regex":
                spans = _regex_matches(normalized, rule.get("patterns") or [])
            elif match_type == "keyword":
                spans = _literal_matches(normalized, rule.get("patterns") or [])
            else:
                raise EngineError(f"unknown match_type: {match_type}")
            filtered = [span for span in spans if not _overlaps(span, protected)]
            if not filtered:
                continue
            orig = original_spans(filtered, mapping)
            if not orig:
                continue
            hits.append({
                "policy_id": policy.get("id"), "rule_id": rule.get("id"),
                "category": category, "action": rule["action"],
                "match_type": match_type, "source": "local",
                "match_count": len(orig), "spans": orig,
            })
    return _finalize_text(text, hits)


def _finalize_text(text: str, hits: list[dict[str, Any]]) -> TextEvaluation:
    actions = {hit["action"] for hit in hits}
    if "block" in actions:
        decision = "block"
    elif "redact" in actions:
        decision = "redact"
    elif "warn" in actions:
        decision = "warn"
    else:
        decision = "allow"
    redact_spans: list[tuple[int, int, str]] = []
    warnings: list[dict[str, Any]] = []
    for hit in hits:
        if hit["action"] == "redact":
            for start, end in hit.get("spans") or []:
                redact_spans.append((start, end, hit["category"]))
        elif hit["action"] == "warn":
            warnings.append({
                "policy_id": hit.get("policy_id"), "rule_id": hit.get("rule_id"),
                "category": hit.get("category"), "action": "warn",
            })
    return TextEvaluation(
        decision=decision, hits=hits, warnings=warnings,
        redacted_text=apply_redactions(text, redact_spans),
    )


def _transform_json_arguments(raw: str, callback: Callable[[str], str]) -> str:
    try:
        parsed = json.loads(raw)
    except (TypeError, json.JSONDecodeError):
        return callback(raw)

    def visit(value: Any) -> Any:
        if isinstance(value, dict):
            return {key: visit(child) for key, child in value.items()}
        if isinstance(value, list):
            return [visit(child) for child in value]
        if isinstance(value, str):
            return callback(value)
        return value

    return json.dumps(visit(parsed), ensure_ascii=False, separators=(",", ":"))


def _walk_message_content(value: Any, callback: Callable[[str], str]) -> Any:
    if isinstance(value, str):
        return callback(value)
    if isinstance(value, list):
        result = []
        for part in value:
            if isinstance(part, str):
                result.append(callback(part))
            elif isinstance(part, dict):
                item = dict(part)
                if item.get("type") == "text" and isinstance(item.get("text"), str):
                    item["text"] = callback(item["text"])
                result.append(item)
            else:
                result.append(part)
        return result
    return value


def _transform_tool_calls(value: Any, callback: Callable[[str], str]) -> Any:
    if not isinstance(value, list):
        return value
    result = []
    for call in value:
        if not isinstance(call, dict):
            result.append(call)
            continue
        item = copy.deepcopy(call)
        function = item.get("function")
        if isinstance(function, dict) and isinstance(function.get("arguments"), str):
            function["arguments"] = _transform_json_arguments(function["arguments"], callback)
        result.append(item)
    return result


def transform_payload(
    payload: dict[str, Any], stage: str, callback: Callable[[str], str]
) -> dict[str, Any]:
    result = copy.deepcopy(payload)
    if stage == "request":
        if "messages" not in result and "input" in result:
            value = result.get("input")
            if isinstance(value, str):
                result["input"] = callback(value)
            elif isinstance(value, list):
                result["input"] = [
                    callback(item) if isinstance(item, str) else item for item in value
                ]
            return result
        for message in result.get("messages") or []:
            if not isinstance(message, dict):
                continue
            if "content" in message:
                message["content"] = _walk_message_content(message["content"], callback)
            if "tool_calls" in message:
                message["tool_calls"] = _transform_tool_calls(message["tool_calls"], callback)
        return result
    for choice in result.get("choices") or []:
        if not isinstance(choice, dict):
            continue
        message = choice.get("message")
        if not isinstance(message, dict):
            continue
        if "content" in message:
            message["content"] = _walk_message_content(message["content"], callback)
        for field_name in ("reasoning_content", "reasoning", "refusal"):
            if isinstance(message.get(field_name), str):
                message[field_name] = callback(message[field_name])
        if "tool_calls" in message:
            message["tool_calls"] = _transform_tool_calls(message["tool_calls"], callback)
    return result


def extract_texts(payload: dict[str, Any], stage: str) -> list[str]:
    texts: list[str] = []

    def collect(value: Any) -> str:
        texts.append(value)
        return value

    transform_payload(payload, stage, collect)
    return texts


@dataclass
class PayloadEvaluation:
    decision: str = "allow"
    hits: list[dict[str, Any]] = field(default_factory=list)
    warnings: list[dict[str, Any]] = field(default_factory=list)
    payload: dict[str, Any] = field(default_factory=dict)


def evaluate_payload(
    payload: dict[str, Any], policies: list[dict[str, Any]], *, stage: str,
    model: str | None = None, max_scan_chars: int = 200000,
) -> PayloadEvaluation:
    all_hits: list[dict[str, Any]] = []
    all_warnings: list[dict[str, Any]] = []

    def callback(text: str) -> str:
        evaluation = evaluate_text(
            text, policies, stage=stage, model=model, max_scan_chars=max_scan_chars
        )
        all_hits.extend(evaluation.hits)
        all_warnings.extend(evaluation.warnings)
        return evaluation.redacted_text

    rewritten = transform_payload(payload, stage, callback)
    actions = {hit["action"] for hit in all_hits}
    if "block" in actions:
        decision = "block"
    elif "redact" in actions:
        decision = "redact"
    elif "warn" in actions:
        decision = "warn"
    else:
        decision = "allow"
    return PayloadEvaluation(
        decision=decision, hits=all_hits, warnings=all_warnings, payload=rewritten
    )


def public_hit(hit: dict[str, Any]) -> dict[str, Any]:
    return {
        key: hit[key]
        for key in ("policy_id", "rule_id", "category", "action", "match_type", "source", "match_count")
        if key in hit
    }
