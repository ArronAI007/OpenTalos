"""HTTP adapter for running one turn through the public OpenTalos API."""

from __future__ import annotations

import asyncio
import json
import time
from collections.abc import AsyncIterator
from typing import Any, Literal

import httpx

from .domain import AgentTurnResult, ToolCallSummary


class OpenTalosClientError(RuntimeError):
    """Raised when OpenTalos cannot create or execute an evaluation task."""


class OpenTalosClient:
    """Small public-API client with no imports from the OpenTalos core packages."""

    def __init__(
        self,
        base_url: str,
        *,
        http_client: httpx.AsyncClient | None = None,
        request_timeout_seconds: float = 30.0,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self._owns_client = http_client is None
        self._client = http_client or httpx.AsyncClient(
            base_url=self.base_url,
            timeout=request_timeout_seconds,
        )
        if http_client is not None and str(http_client.base_url).rstrip("/") != self.base_url:
            raise ValueError("http_client base_url must match base_url")

    async def __aenter__(self) -> "OpenTalosClient":
        return self

    async def __aexit__(self, *_args: object) -> None:
        await self.aclose()

    async def aclose(self) -> None:
        if self._owns_client:
            await self._client.aclose()

    async def model_name(self) -> str | None:
        try:
            response = await self._client.get("/api/config")
            response.raise_for_status()
            value = response.json().get("model_name")
            return str(value) if value is not None else None
        except (httpx.HTTPError, ValueError, AttributeError):
            return None

    async def run_turn(
        self,
        instruction: str,
        *,
        agent_id: str | None = None,
        timeout_seconds: float = 120.0,
    ) -> AgentTurnResult:
        started = time.monotonic()
        task_id: str | None = None
        reply: str | None = None
        final_usage: dict[str, Any] = {}
        tool_calls: list[ToolCallSummary] = []
        error: str | None = None
        status: Literal["completed", "failed", "stopped"] = "failed"

        try:
            response = await self._client.post(
                "/api/tasks",
                json={"agent_id": agent_id},
            )
            response.raise_for_status()
            task_id = str(response.json()["id"])
        except (httpx.HTTPError, KeyError, TypeError, ValueError) as exc:
            return AgentTurnResult(
                task_id="",
                status="failed",
                latency_ms=_elapsed_ms(started),
                error=f"could not create OpenTalos task: {exc}",
            )

        try:
            async with asyncio.timeout(timeout_seconds):
                async with self._client.stream(
                    "POST",
                    f"/api/tasks/{task_id}/messages",
                    json={"content": instruction},
                    headers={"Accept": "text/event-stream"},
                ) as stream:
                    stream.raise_for_status()
                    async for event in iter_sse_json(stream):
                        kind = event.get("type")
                        if kind == "done":
                            reply = str(event.get("reply") or "")
                            usage = event.get("usage")
                            final_usage = usage if isinstance(usage, dict) else {}
                            status = "completed"
                            break
                        if kind == "error":
                            error = str(event.get("message") or "OpenTalos returned an error")
                            status = "failed"
                            break
                        if kind == "stopped":
                            status = "stopped"
                            break
                        if kind == "tool_call":
                            tool_calls.append(
                                ToolCallSummary(
                                    call_id=_optional_str(event.get("call_id")),
                                    name=str(event.get("name") or "unknown"),
                                )
                            )
                        elif kind == "tool_result":
                            _finish_tool_call(tool_calls, event)
        except TimeoutError:
            status = "failed"
            error = f"OpenTalos turn exceeded {timeout_seconds:g}s"
            await self._best_effort_stop(task_id)
        except (httpx.HTTPError, ValueError) as exc:
            status = "failed"
            error = f"OpenTalos stream failed: {exc}"

        if status == "failed" and error is None:
            error = "OpenTalos stream ended without a terminal event"

        latency_ms = _elapsed_ms(started)
        session_id = await self._best_effort_session_id(task_id)
        await self._best_effort_archive(task_id)
        return AgentTurnResult(
            task_id=task_id,
            session_id=session_id,
            reply=reply,
            status=status,
            latency_ms=latency_ms,
            usage=final_usage,
            tool_calls=tool_calls,
            error=error,
        )

    async def _best_effort_session_id(self, task_id: str) -> str | None:
        try:
            response = await self._client.get(
                "/api/sessions",
                params={"task_id": task_id, "limit": 1},
            )
            response.raise_for_status()
            sessions = response.json().get("sessions")
            if isinstance(sessions, list) and sessions:
                value = sessions[0].get("id")
                return str(value) if value else None
        except (httpx.HTTPError, ValueError, AttributeError):
            return None
        return None

    async def _best_effort_archive(self, task_id: str) -> None:
        try:
            await self._client.patch(
                f"/api/tasks/{task_id}",
                json={"archived": True},
            )
        except httpx.HTTPError:
            pass

    async def _best_effort_stop(self, task_id: str) -> None:
        try:
            await self._client.post(f"/api/tasks/{task_id}/stop")
        except httpx.HTTPError:
            pass


async def iter_sse_json(response: httpx.Response) -> AsyncIterator[dict[str, Any]]:
    """Yield JSON objects from the data frames emitted by OpenTalos."""

    async for line in response.aiter_lines():
        if not line.startswith("data:"):
            continue
        payload = line[5:].strip()
        if not payload:
            continue
        try:
            value = json.loads(payload)
        except json.JSONDecodeError as error:
            raise ValueError("OpenTalos emitted invalid SSE JSON") from error
        if not isinstance(value, dict):
            raise ValueError("OpenTalos emitted a non-object SSE event")
        yield value


def _finish_tool_call(calls: list[ToolCallSummary], event: dict[str, Any]) -> None:
    call_id = _optional_str(event.get("call_id"))
    name = str(event.get("name") or "unknown")
    match = next(
        (
            call
            for call in reversed(calls)
            if call.ok is None and call.name == name and (call_id is None or call.call_id == call_id)
        ),
        None,
    )
    if match is None:
        calls.append(
            ToolCallSummary(
                call_id=call_id,
                name=name,
                ok=bool(event.get("ok")),
            )
        )
        return
    match.ok = bool(event.get("ok"))


def _optional_str(value: object) -> str | None:
    return str(value) if value is not None else None


def _elapsed_ms(started: float) -> int:
    return int((time.monotonic() - started) * 1000)
