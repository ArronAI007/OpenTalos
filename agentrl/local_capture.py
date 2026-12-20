"""Import real local trajectories from OpenTalos tasks and external coding agents.

The desktop app already stores OpenTalos chat/agent turns in chat.db (exposed
by /api/tasks + /api/tasks/{id}/messages) and external coding-agent histories
(pi / codex / claude-code / dsh / workbuddy, exposed by /api/local-sessions).
These helpers convert those message streams into canonical AgentRL Episodes so
the bundled 轨迹接入 page can capture OpenTalos and external Agent trajectories
without requiring an OpenAI proxy.
"""

from __future__ import annotations

import json
import os
import urllib.error
import urllib.request
from typing import Any

from domain import Episode, TraceStep


def _base_url() -> str:
    return (os.environ.get("OPENTALOS_BASE_URL") or "http://127.0.0.1:8400").rstrip("/")


def _get_json(url: str, timeout: float = 120.0) -> Any:
    request = urllib.request.Request(url, headers={"Accept": "application/json"})
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return json.loads(response.read().decode("utf-8"))


def _local_tokens(text: str) -> list[int]:
    return [int(value) for value in text.encode("utf-8")] or [0]


def _text(value: Any) -> str:
    if isinstance(value, str):
        return value
    if isinstance(value, list):
        parts: list[str] = []
        for item in value:
            if isinstance(item, str):
                parts.append(item)
            elif isinstance(item, dict) and item.get("text") is not None:
                parts.append(str(item["text"]))
            else:
                parts.append(json.dumps(item, ensure_ascii=False))
        return "".join(parts)
    if value is None:
        return ""
    return json.dumps(value, ensure_ascii=False, sort_keys=True)


def _normalize_messages(messages: list[dict[str, Any]]) -> list[dict[str, Any]]:
    normalized: list[dict[str, Any]] = []
    for raw in messages:
        if not isinstance(raw, dict):
            continue
        kind = str(raw.get("kind") or raw.get("role") or "user").lower()
        content = raw.get("content")
        if kind == "tool":
            record: dict[str, Any] = {}
            if isinstance(content, str):
                try:
                    parsed = json.loads(content)
                except json.JSONDecodeError:
                    parsed = None
                if isinstance(parsed, dict):
                    record = parsed
            elif isinstance(content, dict):
                record = content
            name = str(record.get("name") or raw.get("tool_name") or "tool")
            arguments = record.get("arguments", raw.get("tool_arguments"))
            observation = record.get("result", raw.get("observation"))
            normalized.append(
                {
                    "role": "tool",
                    "tool_name": name,
                    "tool_arguments": (
                        arguments
                        if isinstance(arguments, str)
                        else json.dumps(arguments, ensure_ascii=False, sort_keys=True)
                    )
                    if arguments is not None
                    else None,
                    "observation": (
                        observation
                        if isinstance(observation, str)
                        else json.dumps(observation, ensure_ascii=False)
                    )
                    if observation is not None
                    else None,
                    "content": "",
                }
            )
            continue
        role = "assistant" if kind in {"assistant", "model"} else "user"
        text = _text(content)
        if not text.strip() and kind not in {"assistant", "user"}:
            continue
        normalized.append(
            {
                "role": role,
                "content": text,
                "tool_name": raw.get("tool_name") or raw.get("name"),
                "tool_arguments": raw.get("tool_arguments"),
                "observation": raw.get("observation"),
            }
        )
    return normalized


def build_episode(
    *,
    task_id: str,
    agent_id: str,
    model_id: str | None,
    messages: list[dict[str, Any]],
    metadata: dict[str, Any] | None = None,
    max_steps: int = 40,
) -> Episode | None:
    normalized = _normalize_messages(messages)
    if not normalized:
        return None
    steps: list[TraceStep] = []
    history: list[dict[str, str]] = []
    for message in normalized:
        role = message["role"]
        content = str(message.get("content") or "")
        if role in {"user", "system"}:
            if content.strip():
                history.append({"role": role, "content": content})
            continue
        if role == "assistant":
            completion = content.strip()
            if not completion:
                # An assistant turn may only carry tool metadata.
                tool_name = message.get("tool_name")
                completion = (
                    f"[tool call] {tool_name}" if tool_name else "[assistant turn]"
                )
            current_history = [dict(item) for item in history]
            step = TraceStep(
                index=len(steps),
                prompt_token_ids=_local_tokens(
                    json.dumps(current_history, ensure_ascii=False, sort_keys=True)
                ),
                completion_token_ids=_local_tokens(completion),
                logprobs=[],
                tool_name=message.get("tool_name"),
                tool_arguments=message.get("tool_arguments"),
                observation=message.get("observation"),
                metadata={
                    "model_id": model_id,
                    "request_messages": current_history,
                    "completion_text": completion,
                    "finish_reason": "stop",
                },
            )
            steps.append(step)
            history.append({"role": "assistant", "content": completion})
        else:  # tool result row
            tool_name = str(message.get("tool_name") or "tool")
            arguments = message.get("tool_arguments")
            observation = message.get("observation")
            current_history = [dict(item) for item in history]
            completion = json.dumps(
                {
                    "tool": tool_name,
                    "arguments": arguments,
                    "result": observation,
                },
                ensure_ascii=False,
                sort_keys=True,
            )
            step = TraceStep(
                index=len(steps),
                prompt_token_ids=_local_tokens(
                    json.dumps(current_history, ensure_ascii=False, sort_keys=True)
                ),
                completion_token_ids=_local_tokens(completion),
                logprobs=[],
                tool_name=tool_name,
                tool_arguments=arguments,
                observation=observation,
                metadata={
                    "model_id": model_id,
                    "request_messages": current_history,
                    "completion_text": completion,
                    "finish_reason": "tool",
                },
            )
            steps.append(step)
            history.append({"role": "tool", "content": completion})
        if len(steps) >= max_steps:
            break
    if not steps:
        # No assistant/tool rows: still keep the conversation as one step.
        prompt_text = "\n\n".join(
            f"{item['role']}: {item['content']}" for item in history
        ) or "(empty conversation)"
        steps.append(
            TraceStep(
                index=0,
                prompt_token_ids=_local_tokens(prompt_text),
                completion_token_ids=_local_tokens("[captured conversation]"),
                logprobs=[],
                metadata={
                    "model_id": model_id,
                    "request_messages": history,
                    "completion_text": "[captured conversation]",
                    "finish_reason": "stop",
                },
            )
        )
    final_reward = 1.0 if any(step.tool_name for step in steps) or len(steps) > 0 else 0.0
    return Episode(
        task_id=task_id,
        agent_id=agent_id,
        model_id=model_id,
        status="completed",
        steps=steps,
        final_reward=final_reward,
        metadata={
            "source": (metadata or {}).get("source", agent_id),
            **(metadata or {}),
            "captured_message_count": len(normalized),
        },
    )


def list_opentalos_traces(*, limit: int = 100) -> list[dict[str, Any]]:
    base = _base_url()
    payload = _get_json(f"{base}/api/tasks", timeout=15.0)
    tasks = payload.get("tasks") if isinstance(payload, dict) else []
    traces: list[dict[str, Any]] = []
    for task in tasks if isinstance(tasks, list) else []:
        if not isinstance(task, dict):
            continue
        task_id = str(task.get("id") or "")
        if not task_id:
            continue
        traces.append(
            {
                "id": task_id,
                "title": str(task.get("title") or f"OpenTalos 任务 {task_id[:8]}"),
                "subtitle": f"OpenTalos · {task.get('agent_type') or 'react'}",
                "updated_at": task.get("updated_at") or task.get("created_at"),
                "source": "opentalos",
            }
        )
        if len(traces) >= limit:
            break
    traces.sort(key=lambda item: str(item.get("updated_at") or ""), reverse=True)
    return traces


def list_external_traces(
    *, limit: int = 100, agent: str | None = None
) -> list[dict[str, Any]]:
    base = _base_url()
    query = f"?limit={max(1, min(limit, 250))}"
    if agent:
        query += f"&source={agent}"
    payload = _get_json(f"{base}/api/local-sessions{query}", timeout=120.0)
    sessions = payload.get("sessions") if isinstance(payload, dict) else []
    traces: list[dict[str, Any]] = []
    for session in sessions if isinstance(sessions, list) else []:
        if not isinstance(session, dict):
            continue
        trace_id = str(session.get("id") or "")
        if not trace_id:
            continue
        source_name = str(session.get("source_name") or session.get("source") or "")
        subtitle_parts = [part for part in (source_name, session.get("model"), session.get("cwd")) if part]
        traces.append(
            {
                "id": trace_id,
                "title": str(session.get("title") or session.get("preview") or trace_id),
                "subtitle": " · ".join(str(part) for part in subtitle_parts),
                "preview": session.get("preview"),
                "updated_at": session.get("updated_at"),
                "source": str(session.get("source") or "external"),
            }
        )
        if len(traces) >= limit:
            break
    return traces


def list_local_traces(
    harness: str, *, limit: int = 100, agent: str | None = None
) -> list[dict[str, Any]]:
    if harness == "opentalos":
        return list_opentalos_traces(limit=limit)
    if harness == "external":
        return list_external_traces(limit=limit, agent=agent)
    return []


def import_opentalos_episodes(
    *, limit: int = 5, trace_ids: list[str] | None = None
) -> list[Episode]:
    base = _base_url()
    payload = _get_json(f"{base}/api/tasks", timeout=15.0)
    tasks = payload.get("tasks") if isinstance(payload, dict) else []
    selected = set(trace_ids) if trace_ids is not None else None
    episodes: list[Episode] = []
    max_items = len(selected) if selected is not None else limit
    for task in tasks if isinstance(tasks, list) else []:
        if not isinstance(task, dict) or len(episodes) >= max_items:
            continue
        task_id = str(task.get("id") or "")
        if not task_id or (selected is not None and task_id not in selected):
            continue
        try:
            detail = _get_json(f"{base}/api/tasks/{task_id}/messages", timeout=15.0)
        except (OSError, ValueError, urllib.error.URLError):
            continue
        messages = detail.get("messages") if isinstance(detail, dict) else []
        episode = build_episode(
            task_id=task_id,
            agent_id="opentalos",
            model_id="opentalos",
            messages=messages if isinstance(messages, list) else [],
            metadata={
                "source": "opentalos",
                "task_title": task.get("title"),
                "task_agent_type": task.get("agent_type"),
                "updated_at": task.get("updated_at"),
            },
        )
        if episode is not None:
            episodes.append(episode)
    return episodes


def import_external_episodes(
    *,
    limit: int = 3,
    source: str | None = None,
    trace_ids: list[str] | None = None,
) -> list[Episode]:
    base = _base_url()
    query = "?limit=100" + (f"&source={source}" if source else "")
    payload = _get_json(f"{base}/api/local-sessions{query}", timeout=120.0)
    sessions = payload.get("sessions") if isinstance(payload, dict) else []
    selected = set(trace_ids) if trace_ids is not None else None
    episodes: list[Episode] = []
    max_items = len(selected) if selected is not None else limit
    for session in sessions if isinstance(sessions, list) else []:
        if not isinstance(session, dict) or len(episodes) >= max_items:
            continue
        session_source = str(session.get("source") or "")
        session_id = str(session.get("session_id") or "")
        session_trace_id = str(session.get("id") or f"{session_source}:{session_id}")
        if not session_source or not session_id:
            continue
        if selected is not None and session_trace_id not in selected:
            continue
        try:
            detail = _get_json(
                f"{base}/api/local-sessions/{session_source}/{session_id}",
                timeout=30.0,
            )
        except (OSError, ValueError, urllib.error.URLError):
            continue
        messages = detail.get("messages") if isinstance(detail, dict) else []
        episode = build_episode(
            task_id=session_trace_id,
            agent_id=session_source,
            model_id=str(session.get("model") or session_source),
            messages=messages if isinstance(messages, list) else [],
            metadata={
                "source": "external",
                "external_source": session_source,
                "session_id": session_id,
                "title": session.get("title"),
                "cwd": session.get("cwd"),
                "updated_at": session.get("updated_at"),
            },
        )
        if episode is not None:
            episodes.append(episode)
    return episodes


def import_local_episodes(
    harness: str,
    *,
    limit: int = 5,
    trace_ids: list[str] | None = None,
) -> list[Episode]:
    if harness == "opentalos":
        return import_opentalos_episodes(limit=limit, trace_ids=trace_ids)
    if harness == "external":
        return import_external_episodes(
            limit=max(1, min(limit, 5)), trace_ids=trace_ids
        )
    return []
