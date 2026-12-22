"""Translate Gemini generateContent payloads to canonical Chat payloads."""

from __future__ import annotations

import json
import time
import uuid
from typing import Any


def gemini_request_to_chat(
    payload: dict[str, Any],
    requested_model: str,
) -> dict[str, Any]:
    messages: list[dict[str, Any]] = []
    system = payload.get("systemInstruction") or payload.get("system_instruction")
    if system:
        messages.append({"role": "system", "content": _gemini_text(system.get("parts", []))})
    for content in payload.get("contents", []):
        role = "assistant" if content.get("role") == "model" else "user"
        text_parts: list[str] = []
        thinking_parts: list[str] = []
        tool_calls: list[dict[str, Any]] = []
        tool_results: list[dict[str, Any]] = []
        for part in content.get("parts", []):
            if "text" in part:
                if part.get("thought"):
                    thinking_parts.append(part["text"])
                else:
                    text_parts.append(part["text"])
            if "functionCall" in part:
                call = part["functionCall"]
                tool_calls.append(
                    {
                        "id": call.get("id") or f"call_{uuid.uuid4().hex[:10]}",
                        "type": "function",
                        "function": {
                            "name": call.get("name", ""),
                            "arguments": json.dumps(call.get("args", {})),
                        },
                    }
                )
            if "functionResponse" in part:
                result = part["functionResponse"]
                response = result.get("response", {})
                content_text = (
                    response.get("content")
                    if isinstance(response, dict) and "content" in response
                    else json.dumps(response)
                )
                tool_results.append(
                    {
                        "role": "tool",
                        "tool_call_id": result.get("id", result.get("name", "")),
                        "content": str(content_text),
                        "is_error": bool(isinstance(response, dict) and response.get("error")),
                    }
                )
        if text_parts or tool_calls or thinking_parts:
            message: dict[str, Any] = {
                "role": role,
                "content": "".join(text_parts) or None,
            }
            if thinking_parts:
                message["reasoning_content"] = "".join(thinking_parts)
            if tool_calls:
                message["tool_calls"] = tool_calls
            messages.append(message)
        messages.extend(tool_results)
    generation = payload.get("generationConfig") or payload.get("generation_config") or {}
    translated: dict[str, Any] = {
        "model": requested_model,
        "messages": messages,
        "stream": False,
    }
    for source, target in (
        ("maxOutputTokens", "max_tokens"),
        ("temperature", "temperature"),
        ("topP", "top_p"),
    ):
        if generation.get(source) is not None:
            translated[target] = generation[source]
    declarations = [
        declaration
        for tool in payload.get("tools", [])
        for declaration in tool.get("functionDeclarations", [])
    ]
    if declarations:
        translated["tools"] = [
            {
                "type": "function",
                "function": {
                    "name": declaration.get("name", ""),
                    "description": declaration.get("description", ""),
                    "parameters": declaration.get("parameters", {"type": "object", "properties": {}}),
                },
            }
            for declaration in declarations
        ]
    return translated


def chat_request_to_gemini(payload: dict[str, Any]) -> dict[str, Any]:
    contents: list[dict[str, Any]] = []
    system_parts: list[str] = []
    for message in payload.get("messages", []):
        role = message.get("role")
        if role == "system":
            system_parts.append(_content_text(message.get("content")))
            continue
        if role == "tool":
            response_payload: dict[str, Any] = {"content": message.get("content", "")}
            if message.get("is_error"):
                response_payload["error"] = True
            contents.append(
                {
                    "role": "user",
                    "parts": [
                        {
                            "functionResponse": {
                                "id": message.get("tool_call_id", ""),
                                "name": message.get("name") or message.get("tool_call_id", ""),
                                "response": response_payload,
                            }
                        }
                    ],
                }
            )
            continue
        parts: list[dict[str, Any]] = []
        if message.get("reasoning_content"):
            parts.append({"text": message["reasoning_content"], "thought": True})
        text = _content_text(message.get("content"))
        if text:
            parts.append({"text": text})
        for call in message.get("tool_calls", []):
            try:
                arguments = json.loads(call.get("function", {}).get("arguments") or "{}")
            except json.JSONDecodeError:
                arguments = {}
            parts.append(
                {
                    "functionCall": {
                        "id": call.get("id") or "",
                        "name": call.get("function", {}).get("name", ""),
                        "args": arguments,
                    }
                }
            )
        contents.append(
            {
                "role": "model" if role == "assistant" else "user",
                "parts": parts,
            }
        )
    translated: dict[str, Any] = {"contents": contents}
    if system_parts:
        translated["systemInstruction"] = {
            "parts": [{"text": "\n\n".join(system_parts)}]
        }
    generation: dict[str, Any] = {}
    for source, target in (
        ("max_tokens", "maxOutputTokens"),
        ("temperature", "temperature"),
        ("top_p", "topP"),
    ):
        if payload.get(source) is not None:
            generation[target] = payload[source]
    if generation:
        translated["generationConfig"] = generation
    effort = payload.get("reasoning_effort")
    if effort:
        budgets = {"low": 1024, "medium": 4096, "high": 8192}
        budget = budgets.get(str(effort).lower())
        if budget is not None:
            translated["generationConfig"] = {
                **translated.get("generationConfig", {}),
                "thinkingConfig": {"thinkingBudget": budget, "includeThoughts": True},
            }
    if payload.get("tools"):
        translated["tools"] = [
            {
                "functionDeclarations": [
                    {
                        "name": tool["function"]["name"],
                        "description": tool["function"].get("description", ""),
                        "parameters": tool["function"].get("parameters", {}),
                    }
                    for tool in payload["tools"]
                ]
            }
        ]
    return translated


def chat_response_to_gemini(
    payload: dict[str, Any],
    requested_model: str,
) -> dict[str, Any]:
    choice = (payload.get("choices") or [{}])[0]
    message = choice.get("message", {})
    parts: list[dict[str, Any]] = []
    if message.get("reasoning_content"):
        parts.append({"text": message["reasoning_content"], "thought": True})
    if message.get("content") is not None:
        parts.append({"text": message["content"]})
    for call in message.get("tool_calls", []):
        try:
            arguments = json.loads(call.get("function", {}).get("arguments") or "{}")
        except json.JSONDecodeError:
            arguments = {}
        parts.append(
            {
                "functionCall": {
                    "id": call.get("id") or "",
                    "name": call.get("function", {}).get("name", ""),
                    "args": arguments,
                }
            }
        )
    usage = payload.get("usage", {})
    prompt_tokens = int(usage.get("prompt_tokens") or 0)
    completion_tokens = int(usage.get("completion_tokens") or 0)
    return {
        "candidates": [
            {
                "content": {"role": "model", "parts": parts},
                "finishReason": _gemini_finish_reason(choice.get("finish_reason")),
                "index": 0,
            }
        ],
        "usageMetadata": {
            "promptTokenCount": prompt_tokens,
            "candidatesTokenCount": completion_tokens,
            "totalTokenCount": int(usage.get("total_tokens") or prompt_tokens + completion_tokens),
        },
        "modelVersion": requested_model,
    }


class GeminiInboundStreamAdapter:
    def __init__(self, requested_model: str) -> None:
        self.requested_model = requested_model
        self.usage: dict[str, int] = {}
        self.finish_reason: str | None = None
        self.saw_chunk = False

    def feed(self, chunk: dict[str, Any]) -> list[dict[str, Any]]:
        self.saw_chunk = True
        choice = (chunk.get("choices") or [{}])[0]
        delta = choice.get("delta", {}) or {}
        if choice.get("finish_reason"):
            self.finish_reason = choice.get("finish_reason")
        usage = chunk.get("usage") or {}
        if usage:
            self.usage = {
                "promptTokenCount": int(
                    usage.get("prompt_tokens")
                    or (usage.get("prompt_tokens_details") or {}).get("cached_tokens")
                    or self.usage.get("promptTokenCount", 0)
                ),
                "candidatesTokenCount": int(
                    usage.get("completion_tokens")
                    or self.usage.get("candidatesTokenCount", 0)
                ),
                "totalTokenCount": int(
                    usage.get("total_tokens") or self.usage.get("totalTokenCount", 0)
                ),
            }
        parts: list[dict[str, Any]] = []
        if delta.get("reasoning_content"):
            parts.append({"text": delta["reasoning_content"], "thought": True})
        if delta.get("content"):
            parts.append({"text": delta["content"]})
        for call in delta.get("tool_calls") or []:
            function = call.get("function") or {}
            try:
                arguments = json.loads(function.get("arguments") or "{}") if function.get("arguments") else {}
            except json.JSONDecodeError:
                arguments = {}
            if call.get("id") or function.get("name"):
                parts.append(
                    {
                        "functionCall": {
                            "id": call.get("id") or "",
                            "name": function.get("name", ""),
                            "args": arguments,
                        }
                    }
                )
        if not parts:
            return []
        payload: dict[str, Any] = {
            "candidates": [
                {
                    "content": {"role": "model", "parts": parts},
                    "index": 0,
                }
            ],
            "modelVersion": self.requested_model,
        }
        if self.usage:
            payload["usageMetadata"] = self.usage
        return [payload]

    def finish(self, finish_reason: str | None) -> list[dict[str, Any]]:
        payload: dict[str, Any] = {
            "candidates": [
                {
                    "content": {"role": "model", "parts": []},
                    "finishReason": _gemini_finish_reason(finish_reason or self.finish_reason),
                    "index": 0,
                }
            ],
            "modelVersion": self.requested_model,
        }
        if self.usage:
            payload["usageMetadata"] = self.usage
        return [payload]


def _gemini_text(parts: list[dict[str, Any]]) -> str:
    return "".join(part.get("text", "") for part in parts if "text" in part)


def _gemini_finish_reason(reason: str | None) -> str:
    return {
        "stop": "STOP",
        "length": "MAX_TOKENS",
        "tool_calls": "STOP",
    }.get(reason or "", "STOP")


def gemini_response_to_chat(payload: dict[str, Any], requested_model: str) -> dict[str, Any]:
    candidate = (payload.get("candidates") or [{}])[0]
    parts = candidate.get("content", {}).get("parts", [])
    text_parts: list[str] = []
    thinking_parts: list[str] = []
    tool_calls: list[dict[str, Any]] = []
    for part in parts:
        if "text" in part:
            if part.get("thought"):
                thinking_parts.append(part["text"])
            else:
                text_parts.append(part["text"])
        if "functionCall" in part:
            call = part["functionCall"]
            tool_calls.append(
                {
                    "id": call.get("id") or f"call_{uuid.uuid4().hex[:10]}",
                    "type": "function",
                    "function": {
                        "name": call.get("name", ""),
                        "arguments": json.dumps(call.get("args", {})),
                    },
                }
            )
    message: dict[str, Any] = {
        "role": "assistant",
        "content": "".join(text_parts) or None,
    }
    if thinking_parts:
        message["reasoning_content"] = "".join(thinking_parts)
    if tool_calls:
        message["tool_calls"] = tool_calls
    usage = payload.get("usageMetadata", {})
    prompt_tokens = int(usage.get("promptTokenCount") or 0)
    completion_tokens = int(usage.get("candidatesTokenCount") or 0)
    return {
        "id": f"chatcmpl-{uuid.uuid4().hex[:12]}",
        "object": "chat.completion",
        "created": int(time.time()),
        "model": requested_model,
        "choices": [
            {
                "index": 0,
                "message": message,
                "finish_reason": "tool_calls" if tool_calls else _chat_finish_reason(candidate.get("finishReason")),
            }
        ],
        "usage": {
            "prompt_tokens": prompt_tokens,
            "completion_tokens": completion_tokens,
            "total_tokens": int(usage.get("totalTokenCount") or prompt_tokens + completion_tokens),
        },
    }


def gemini_stream_to_chat(payload: dict[str, Any], requested_model: str) -> dict[str, Any]:
    candidate = (payload.get("candidates") or [{}])[0]
    parts = candidate.get("content", {}).get("parts", [])
    delta: dict[str, Any] = {}
    text = "".join(
        part.get("text", "") for part in parts if "text" in part and not part.get("thought")
    )
    if text:
        delta["content"] = text
    thinking = "".join(
        part.get("text", "") for part in parts if "text" in part and part.get("thought")
    )
    if thinking:
        delta["reasoning_content"] = thinking
    tool_calls = []
    for part in parts:
        if "functionCall" in part:
            call = part["functionCall"]
            tool_calls.append(
                {
                    "index": len(tool_calls),
                    "id": call.get("id") or f"call_{uuid.uuid4().hex[:10]}",
                    "type": "function",
                    "function": {
                        "name": call.get("name", ""),
                        "arguments": json.dumps(call.get("args", {})),
                    },
                }
            )
    if tool_calls:
        delta["tool_calls"] = tool_calls
    finish = _chat_finish_reason(candidate.get("finishReason"))
    return {
        "id": f"chatcmpl-{uuid.uuid4().hex[:12]}",
        "object": "chat.completion.chunk",
        "model": requested_model,
        "choices": [
            {
                "index": 0,
                "delta": delta,
                "finish_reason": finish if candidate.get("finishReason") else None,
            }
        ],
    }


def _content_text(value: Any) -> str:
    if isinstance(value, str):
        return value
    if isinstance(value, list):
        return "".join(
            part.get("text", "")
            for part in value
            if isinstance(part, dict) and part.get("type") == "text"
        )
    return "" if value is None else str(value)


def _chat_finish_reason(reason: str | None) -> str:
    return {
        "STOP": "stop",
        "MAX_TOKENS": "length",
        "SAFETY": "content_filter",
    }.get(reason or "", "stop")
