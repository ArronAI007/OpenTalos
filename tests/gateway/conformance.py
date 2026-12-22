"""Shared helpers for gateway behavior conformance tests (016 T002)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

FIXTURE_DIR = Path(__file__).resolve().parents[1] / "fixtures" / "gateway_conformance"
INBOUND_PROTOCOLS = ("openai-chat", "openai-responses", "anthropic-messages", "gemini")
UPSTREAM_PROTOCOLS = ("openai-compatible", "openai-responses", "anthropic", "gemini")


def load_cases() -> list[dict[str, Any]]:
    cases: list[dict[str, Any]] = []
    for path in sorted(FIXTURE_DIR.glob("*.json")):
        payload = json.loads(path.read_text(encoding="utf-8"))
        cases.extend(payload.get("cases", []))
    return cases


def inbound_request_to_chat(protocol: str, payload: dict[str, Any]) -> dict[str, Any]:
    from gateway.inbound_anthropic import anthropic_request_to_chat
    from gateway.inbound_gemini import gemini_request_to_chat
    from gateway.inbound_responses import responses_request_to_chat

    if protocol == "openai-chat":
        return payload
    if protocol == "openai-responses":
        return responses_request_to_chat(payload)
    if protocol == "anthropic-messages":
        return anthropic_request_to_chat(payload)
    if protocol == "gemini":
        return gemini_request_to_chat(payload, str(payload.get("model") or "model"))
    raise ValueError(protocol)


def chat_response_to_inbound(protocol: str, response: dict[str, Any]) -> dict[str, Any]:
    from gateway.service import _response_from_chat

    return _response_from_chat(response, protocol, "requested")


def chat_request_to_upstream(upstream_protocol: str, payload: dict[str, Any]) -> dict[str, Any]:
    from gateway.inbound_gemini import chat_request_to_gemini
    from gateway.inbound_responses import chat_request_to_responses
    from gateway.translation import openai_to_anthropic_request

    if upstream_protocol == "openai-compatible":
        return payload
    if upstream_protocol == "openai-responses":
        return chat_request_to_responses(payload)
    if upstream_protocol == "anthropic":
        return openai_to_anthropic_request(payload, str(payload.get("model") or "model"))
    if upstream_protocol == "gemini":
        return chat_request_to_gemini(payload)
    raise ValueError(upstream_protocol)
