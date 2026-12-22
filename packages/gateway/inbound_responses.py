"""Translate OpenAI Responses API payloads to and from canonical Chat payloads."""

from __future__ import annotations

import json
import time
import uuid
from typing import Any


def responses_request_to_chat(payload: dict[str, Any]) -> dict[str, Any]:
    messages: list[dict[str, Any]] = []
    if payload.get("instructions"):
        messages.append({"role": "system", "content": payload["instructions"]})

    # Codex emits one Responses ``function_call`` item per parallel call and
    # only then the matching outputs. Chat APIs require a single assistant
    # message carrying all tool_calls, immediately followed by the tool
    # messages. Buffer assistant text + calls and flush before the outputs.
    pending_message: dict[str, Any] | None = None
    pending_calls: list[dict[str, Any]] = []

    def flush_pending() -> None:
        nonlocal pending_message, pending_calls
        if pending_message is not None or pending_calls:
            message = pending_message or {"role": "assistant", "content": None}
            if pending_calls:
                message["tool_calls"] = pending_calls
            messages.append(message)
        pending_message = None
        pending_calls = []

    source_input = payload.get("input", [])
    if isinstance(source_input, str):
        messages.append({"role": "user", "content": source_input})
    else:
        for item in source_input:
            if not isinstance(item, dict):
                continue
            item_type = item.get("type")
            if item_type == "function_call":
                if pending_message is None:
                    pending_message = {"role": "assistant", "content": None}
                pending_calls.append(
                    {
                        "id": item.get("call_id") or item.get("id", ""),
                        "type": "function",
                        "function": {
                            "name": item.get("name", ""),
                            "arguments": item.get("arguments", "{}"),
                        },
                    }
                )
                continue
            if item_type == "function_call_output":
                flush_pending()
                messages.append(
                    {
                        "role": "tool",
                        "tool_call_id": item.get("call_id", ""),
                        "content": _text(item.get("output")),
                    }
                )
                continue
            if item_type == "reasoning":
                if pending_message is None:
                    pending_message = {"role": "assistant", "content": None}
                summary = item.get("summary") or item.get("content") or []
                if isinstance(summary, str):
                    reasoning = summary
                else:
                    reasoning = "".join(
                        part.get("text", "")
                        for part in summary
                        if isinstance(part, dict)
                    )
                if reasoning:
                    pending_message["reasoning_content"] = (
                        str(pending_message.get("reasoning_content") or "") + reasoning
                    )
                continue
            role = item.get("role", "user")
            content = _responses_content(item.get("content"))
            if role == "assistant":
                flush_pending()
                if content:
                    pending_message = {"role": "assistant", "content": content}
                continue
            flush_pending()
            messages.append({"role": role, "content": content})
    flush_pending()

    translated: dict[str, Any] = {
        "model": payload["model"],
        "messages": messages,
        "stream": bool(payload.get("stream")),
    }
    for source, target in (
        ("max_output_tokens", "max_tokens"),
        ("temperature", "temperature"),
        ("top_p", "top_p"),
        ("tool_choice", "tool_choice"),
    ):
        if payload.get(source) is not None:
            translated[target] = payload[source]
    if payload.get("tools"):
        translated["tools"] = [
            {
                "type": "function",
                "function": {
                    "name": tool.get("name", ""),
                    "description": tool.get("description", ""),
                    "parameters": tool.get("parameters", {"type": "object", "properties": {}}),
                },
            }
            for tool in payload["tools"]
            if tool.get("type") == "function"
        ]
    return translated

def chat_request_to_responses(payload: dict[str, Any]) -> dict[str, Any]:
    instructions: list[str] = []
    input_items: list[dict[str, Any]] = []
    for message in payload.get("messages", []):
        if message.get("role") == "system":
            instructions.append(_responses_content(message.get("content")))
            continue
        if message.get("role") == "tool":
            input_items.append(
                {
                    "type": "function_call_output",
                    "call_id": message.get("tool_call_id", ""),
                    "output": _responses_content(message.get("content")),
                }
            )
            continue
        input_items.append(
            {
                "role": message.get("role", "user"),
                "content": [
                    {
                        "type": "input_text" if message.get("role") != "assistant" else "output_text",
                        "text": _responses_content(message.get("content")),
                    }
                ],
            }
        )
        if message.get("reasoning_content"):
            input_items.append(
                {
                    "type": "reasoning",
                    "summary": [
                        {"type": "summary_text", "text": message["reasoning_content"]}
                    ],
                }
            )
        for call in message.get("tool_calls", []):
            input_items.append(
                {
                    "type": "function_call",
                    "call_id": call.get("id", ""),
                    "name": call.get("function", {}).get("name", ""),
                    "arguments": call.get("function", {}).get("arguments", "{}"),
                }
            )
    translated: dict[str, Any] = {
        "model": payload["model"],
        "input": input_items,
        "stream": bool(payload.get("stream")),
    }
    if instructions:
        translated["instructions"] = "\n\n".join(instructions)
    if payload.get("max_tokens") is not None:
        translated["max_output_tokens"] = payload["max_tokens"]
    for key in ("temperature", "top_p", "tool_choice"):
        if payload.get(key) is not None:
            translated[key] = payload[key]
    if payload.get("tools"):
        translated["tools"] = [
            {
                "type": "function",
                "name": tool["function"]["name"],
                "description": tool["function"].get("description", ""),
                "parameters": tool["function"].get("parameters", {}),
            }
            for tool in payload["tools"]
        ]
    if payload.get("reasoning_effort"):
        translated["reasoning"] = {"effort": payload["reasoning_effort"]}
    return translated


def chat_response_to_responses(
    payload: dict[str, Any],
    requested_model: str,
) -> dict[str, Any]:
    choice = (payload.get("choices") or [{}])[0]
    message = choice.get("message", {})
    output: list[dict[str, Any]] = []
    text = message.get("content")
    if text is not None:
        output.append(
            {
                "id": f"msg_{uuid.uuid4().hex[:12]}",
                "type": "message",
                "status": "completed",
                "role": "assistant",
                "content": [{"type": "output_text", "text": text, "annotations": []}],
            }
        )
    if message.get("reasoning_content"):
        output.insert(
            0,
            {
                "id": f"rs_{uuid.uuid4().hex[:12]}",
                "type": "reasoning",
                "summary": [{"type": "summary_text", "text": message["reasoning_content"]}],
            },
        )
    for call in message.get("tool_calls", []):
        output.append(
            {
                "id": f"fc_{call.get('id', uuid.uuid4().hex[:12])}",
                "type": "function_call",
                "status": "completed",
                "call_id": call.get("id", ""),
                "name": call.get("function", {}).get("name", ""),
                "arguments": call.get("function", {}).get("arguments", "{}"),
            }
        )
    usage = payload.get("usage", {})
    return {
        "id": f"resp_{uuid.uuid4().hex[:12]}",
        "object": "response",
        "created_at": int(time.time()),
        "status": "completed",
        "model": requested_model,
        "output": output,
        "output_text": text or "",
        "parallel_tool_calls": True,
        "usage": {
            "input_tokens": int(usage.get("prompt_tokens") or 0),
            "output_tokens": int(usage.get("completion_tokens") or 0),
            "total_tokens": int(usage.get("total_tokens") or 0),
        },
    }


def responses_response_to_chat(payload: dict[str, Any]) -> dict[str, Any]:
    text_parts: list[str] = []
    reasoning_parts: list[str] = []
    tool_calls: list[dict[str, Any]] = []
    for item in payload.get("output", []):
        item_type = item.get("type")
        if item_type == "message":
            for content in item.get("content", []):
                if content.get("type") in {"output_text", "text"}:
                    text_parts.append(content.get("text", ""))
        elif item_type == "reasoning":
            for summary in item.get("summary", []):
                reasoning_parts.append(summary.get("text", ""))
        elif item_type == "function_call":
            tool_calls.append(
                {
                    "id": item.get("call_id") or item.get("id", ""),
                    "type": "function",
                    "function": {
                        "name": item.get("name", ""),
                        "arguments": item.get("arguments", "{}"),
                    },
                }
            )
    message: dict[str, Any] = {
        "role": "assistant",
        "content": "".join(text_parts) or None,
    }
    if reasoning_parts:
        message["reasoning_content"] = "".join(reasoning_parts)
    if tool_calls:
        message["tool_calls"] = tool_calls
    usage = payload.get("usage", {})
    input_tokens = int(usage.get("input_tokens") or 0)
    output_tokens = int(usage.get("output_tokens") or 0)
    return {
        "id": payload.get("id") or f"chatcmpl-{uuid.uuid4().hex[:12]}",
        "object": "chat.completion",
        "created": int(time.time()),
        "model": payload.get("model", ""),
        "choices": [
            {
                "index": 0,
                "message": message,
                "finish_reason": "tool_calls" if tool_calls else "stop",
            }
        ],
        "usage": {
            "prompt_tokens": input_tokens,
            "completion_tokens": output_tokens,
            "total_tokens": int(usage.get("total_tokens") or input_tokens + output_tokens),
        },
    }


class ResponsesStreamAdapter:
    """Translate canonical Chat SSE chunks into a complete Responses stream.

    Codex finalizes a turn from ``response.completed.response.output``; emitting
    only text deltas (or a completion with an empty output array) makes the UI
    show a partial sentence and then mark the task complete without an agent
    message.  Keep the full message/function-call items here so the terminal
    event is self-contained.
    """

    def __init__(self, requested_model: str) -> None:
        self.requested_model = requested_model
        self.response_id = f"resp_{uuid.uuid4().hex[:12]}"
        self.sequence = 0
        self.started = False
        self.text_item: dict[str, Any] | None = None
        self.text_parts: list[str] = []
        self.tool_items: dict[int, dict[str, Any]] = {}
        self.output: list[dict[str, Any]] = []
        self.usage: dict[str, Any] | None = None
        self.reasoning_item: dict[str, Any] | None = None
        self.reasoning_parts: list[str] = []

    def start(self) -> list[dict[str, Any]]:
        if self.started:
            return []
        self.started = True
        return [self._event("response.created", response=self._response("in_progress"))]

    def feed(self, chunk: dict[str, Any]) -> list[dict[str, Any]]:
        events = self.start()
        choice = (chunk.get("choices") or [{}])[0]
        delta = choice.get("delta", {}) or {}
        if chunk.get("usage"):
            self.usage = chunk["usage"]

        reasoning = delta.get("reasoning_content")
        if reasoning:
            if self.reasoning_item is None:
                self.reasoning_item = {
                    "id": f"rs_{uuid.uuid4().hex[:12]}",
                    "type": "reasoning",
                    "summary": [{"type": "summary_text", "text": ""}],
                }
                self.output.append(self.reasoning_item)
                events.append(
                    self._event(
                        "response.output_item.added",
                        output_index=self.output.index(self.reasoning_item),
                        item=self.reasoning_item,
                    )
                )
            self.reasoning_parts.append(str(reasoning))
            events.append(
                self._event(
                    "response.reasoning_summary_text.delta",
                    item_id=self.reasoning_item["id"],
                    output_index=self.output.index(self.reasoning_item),
                    delta=str(reasoning),
                )
            )
        content = delta.get("content")
        if content:
            if self.text_item is None:
                self.text_item = {
                    "id": f"msg_{uuid.uuid4().hex[:12]}",
                    "type": "message",
                    "status": "in_progress",
                    "role": "assistant",
                    "content": [],
                }
                self.output.append(self.text_item)
                events.append(
                    self._event(
                        "response.output_item.added",
                        output_index=self.output.index(self.text_item),
                        item=self.text_item,
                    )
                )
                events.append(
                    self._event(
                        "response.content_part.added",
                        item_id=self.text_item["id"],
                        output_index=self.output.index(self.text_item),
                        content_index=0,
                        part={"type": "output_text", "text": "", "annotations": []},
                    )
                )
            self.text_parts.append(str(content))
            events.append(
                self._event(
                    "response.output_text.delta",
                    item_id=self.text_item["id"],
                    output_index=self.output.index(self.text_item),
                    content_index=0,
                    delta=str(content),
                )
            )

        for call in delta.get("tool_calls") or []:
            index = int(call.get("index", 0))
            item = self.tool_items.get(index)
            if item is None:
                call_id = str(call.get("id") or f"call_{uuid.uuid4().hex[:12]}")
                item = {
                    "id": f"fc_{call_id}",
                    "type": "function_call",
                    "status": "in_progress",
                    "call_id": call_id,
                    "name": (call.get("function") or {}).get("name", ""),
                    "arguments": "",
                }
                self.tool_items[index] = item
                self.output.append(item)
                events.append(
                    self._event(
                        "response.output_item.added",
                        output_index=self.output.index(item),
                        item=item,
                    )
                )
            function = call.get("function") or {}
            if function.get("name") and not item["name"]:
                item["name"] = function["name"]
            arguments = function.get("arguments") or ""
            if arguments:
                item["arguments"] += arguments
                events.append(
                    self._event(
                        "response.function_call_arguments.delta",
                        item_id=item["id"],
                        output_index=self.output.index(item),
                        delta=arguments,
                    )
                )
        return events

    def finish(self, finish_reason: str | None) -> list[dict[str, Any]]:
        events = self.start()
        if self.reasoning_item is not None:
            text = "".join(self.reasoning_parts)
            self.reasoning_item["summary"] = [{"type": "summary_text", "text": text}]
            events.append(
                self._event(
                    "response.output_item.done",
                    output_index=self.output.index(self.reasoning_item),
                    item=self.reasoning_item,
                )
            )
        if self.text_item is not None:
            index = self.output.index(self.text_item)
            text = "".join(self.text_parts)
            part = {"type": "output_text", "text": text, "annotations": []}
            events.append(
                self._event(
                    "response.output_text.done",
                    item_id=self.text_item["id"],
                    output_index=index,
                    content_index=0,
                    text=text,
                )
            )
            events.append(
                self._event(
                    "response.content_part.done",
                    item_id=self.text_item["id"],
                    output_index=index,
                    content_index=0,
                    part=part,
                )
            )
            self.text_item["status"] = "completed"
            self.text_item["content"] = [part]
            events.append(
                self._event(
                    "response.output_item.done",
                    output_index=index,
                    item=self.text_item,
                )
            )
        for index, item in self.tool_items.items():
            item_index = self.output.index(item)
            arguments = item["arguments"] or "{}"
            item["arguments"] = arguments
            events.append(
                self._event(
                    "response.function_call_arguments.done",
                    item_id=item["id"],
                    output_index=item_index,
                    arguments=arguments,
                )
            )
            item["status"] = "completed"
            events.append(
                self._event(
                    "response.output_item.done",
                    output_index=item_index,
                    item=item,
                )
            )
        response = self._response("completed", finish_reason=finish_reason)
        response["output"] = self.output
        if self.usage:
            response["usage"] = self._usage()
        events.append(self._event("response.completed", response=response))
        return events

    def _usage(self) -> dict[str, Any]:
        usage = self.usage or {}
        return {
            "input_tokens": int(usage.get("prompt_tokens") or 0),
            "output_tokens": int(usage.get("completion_tokens") or 0),
            "total_tokens": int(
                usage.get("total_tokens")
                or int(usage.get("prompt_tokens") or 0) + int(usage.get("completion_tokens") or 0)
            ),
            "input_tokens_details": {
                "cached_tokens": int(
                    (usage.get("prompt_tokens_details") or {}).get("cached_tokens") or 0
                )
            },
            "output_tokens_details": {
                "reasoning_tokens": int(
                    (usage.get("completion_tokens_details") or {}).get("reasoning_tokens") or 0
                )
            },
        }

    def _response(self, status: str, finish_reason: str | None = None) -> dict[str, Any]:
        response: dict[str, Any] = {
            "id": self.response_id,
            "object": "response",
            "created_at": int(time.time()),
            "status": status,
            "model": self.requested_model,
            "output": [],
        }
        if finish_reason is not None:
            response["finish_reason"] = finish_reason
        return response

    def _event(self, event_type: str, **fields: Any) -> dict[str, Any]:
        self.sequence += 1
        return {"type": event_type, "sequence_number": self.sequence, **fields}


def _responses_content(content: Any) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return "".join(
            item.get("text", "")
            for item in content
            if isinstance(item, dict) and item.get("type") in {"input_text", "output_text", "text"}
        )
    return "" if content is None else str(content)


def _text(value: Any) -> str:
    if isinstance(value, str):
        return value
    return json.dumps(value, ensure_ascii=False)
