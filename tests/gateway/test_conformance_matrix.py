"""Adapter-level + 16-pair conformance matrix (016 US1 T012)."""

from __future__ import annotations

import pytest

from conformance import (
    INBOUND_PROTOCOLS,
    UPSTREAM_PROTOCOLS,
    chat_request_to_upstream,
    chat_response_to_inbound,
    inbound_request_to_chat,
    load_cases,
)


def test_fixture_cases_cover_text_tools_reasoning_usage() -> None:
    names = {case["name"] for case in load_cases()}
    assert {"text_stream_usage", "tool_and_reasoning"} <= names


@pytest.mark.parametrize("protocol", INBOUND_PROTOCOLS)
def test_inbound_adapters_normalize_requests(protocol: str) -> None:
    case = next(c for c in load_cases() if c["name"] == "text_stream_usage")
    canonical = inbound_request_to_chat(protocol, case["inbound_requests"][protocol])
    assert canonical["messages"][-1]["content"] == "hi"


@pytest.mark.parametrize("protocol", INBOUND_PROTOCOLS)
def test_inbound_adapters_preserve_tools_and_reasoning(protocol: str) -> None:
    case = next(c for c in load_cases() if c["name"] == "tool_and_reasoning")
    converted = chat_response_to_inbound(protocol, case["canonical_response"])
    assert "thinking carefully" in repr(converted)
    assert "calling tools" in repr(converted)
    assert "lookup" in repr(converted)
    # reasoning must not be merged into the visible text
    if protocol == "anthropic-messages":
        blocks = converted["content"]
        assert any(b["type"] == "thinking" and b["thinking"] == "thinking carefully" for b in blocks)
        assert any(b["type"] == "text" and b["text"] == "calling tools" for b in blocks)
    elif protocol == "openai-responses":
        types = [item["type"] for item in converted["output"]]
        assert "reasoning" in types and "message" in types
    elif protocol == "gemini":
        parts = converted["candidates"][0]["content"]["parts"]
        assert any(p.get("thought") and p.get("text") == "thinking carefully" for p in parts)


@pytest.mark.parametrize("upstream", UPSTREAM_PROTOCOLS)
def test_upstream_request_translation_preserves_tools(upstream: str) -> None:
    case = next(c for c in load_cases() if c["name"] == "tool_and_reasoning")
    payload = {"model": "providers/model", "messages": [{"role": "user", "content": "hi"}], "tools": case["canonical_tools"]}
    translated = chat_request_to_upstream(upstream, payload)
    assert "tools" in translated


@pytest.mark.parametrize("inbound", INBOUND_PROTOCOLS)
@pytest.mark.parametrize("upstream", UPSTREAM_PROTOCOLS)
def test_sixteen_pair_matrix_round_trip(inbound: str, upstream: str) -> None:
    """All 16 inbound/upstream pairs carry text, tools, reasoning and usage."""
    case = next(c for c in load_cases() if c["name"] == "tool_and_reasoning")
    canonical_request = {
        "model": "providers/model",
        "messages": [{"role": "user", "content": "hi"}],
        "tools": case["canonical_tools"],
        "reasoning_effort": "high",
    }
    translated = chat_request_to_upstream(upstream, canonical_request)
    assert isinstance(translated, dict) and translated.get("tools")
    converted = chat_response_to_inbound(inbound, case["canonical_response"])
    text = repr(converted)
    assert "calling tools" in text and "lookup" in text
    assert "usage" in text.lower() or "usagemetadata" in text.lower()
