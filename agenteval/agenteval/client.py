"""HTTP adapter for running one turn through the public OpenTalos API."""

from __future__ import annotations

import asyncio
import json
import time
from collections.abc import AsyncIterator, Sequence
from typing import Any, Literal

import httpx

from .domain import AgentTurnResult, ToolCallSummary, TurnResult


class OpenTalosClient:
    """Small public-API client with no imports from the OpenTalos core packages."""

    def __init__(
        self,
        base_url: str,
        *,
        http_client: httpx.AsyncClient | None = None,
        request_timeout_seconds: float = 30.0,
        max_steps: int | None = 32,
    ) -> None:
        self.max_steps = max_steps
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
        return await self.run_turns(
            [instruction],
            agent_id=agent_id,
            timeout_seconds=timeout_seconds,
        )

    async def run_turns(
        self,
        turns: Sequence[str],
        *,
        agent_id: str | None = None,
        timeout_seconds: float = 120.0,
    ) -> AgentTurnResult:
        if not turns:
            raise ValueError("at least one turn is required")
        started = time.monotonic()
        task_id: str | None = None

        try:
            create_payload: dict[str, Any] = {"agent_id": agent_id}
            if self.max_steps is not None:
                create_payload["max_steps"] = self.max_steps
            response = await self._client.post(
                "/api/tasks",
                json=create_payload,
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

        turn_results: list[TurnResult] = []
        tool_calls: list[ToolCallSummary] = []
        usage: dict[str, Any] = {}
        for index, instruction in enumerate(turns):
            turn = await self._run_streamed_turn(
                task_id,
                instruction,
                index=index,
                timeout_seconds=timeout_seconds,
            )
            turn_results.append(turn)
            tool_calls.extend(turn.tool_calls)
            _merge_usage(usage, turn.usage)
            if turn.status != "completed":
                break

        final_turn = turn_results[-1]
        status: Literal["completed", "failed", "stopped"] = (
            "completed"
            if len(turn_results) == len(turns)
            and all(turn.status == "completed" for turn in turn_results)
            else final_turn.status
        )
        latency_ms = _elapsed_ms(started)
        session_id = await self._best_effort_session_id(task_id)
        await self._best_effort_archive(task_id)
        return AgentTurnResult(
            task_id=task_id,
            session_id=session_id,
            reply=final_turn.reply,
            status=status,
            latency_ms=latency_ms,
            usage=usage,
            tool_calls=tool_calls,
            turns=turn_results,
            error=next(
                (turn.error for turn in turn_results if turn.error is not None),
                None,
            ),
            timed_out=any(turn.timed_out for turn in turn_results),
        )

    async def _run_streamed_turn(
        self,
        task_id: str,
        instruction: str,
        *,
        index: int,
        timeout_seconds: float,
    ) -> TurnResult:
        started = time.monotonic()
        reply: str | None = None
        usage: dict[str, Any] = {}
        tool_calls: list[ToolCallSummary] = []
        error: str | None = None
        status: Literal["completed", "failed", "stopped"] = "failed"
        timed_out = False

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
                            event_usage = event.get("usage")
                            usage = event_usage if isinstance(event_usage, dict) else {}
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
                                    turn_index=index,
                                    call_id=_optional_str(event.get("call_id")),
                                    name=str(event.get("name") or "unknown"),
                                )
                            )
                        elif kind == "tool_result":
                            _finish_tool_call(tool_calls, event, turn_index=index)
        except TimeoutError:
            status = "failed"
            timed_out = True
            error = f"OpenTalos turn {index} exceeded {timeout_seconds:g}s"
            await self._best_effort_stop(task_id)
        except (httpx.HTTPError, ValueError) as exc:
            status = "failed"
            error = f"OpenTalos stream failed in turn {index}: {exc}"

        if status == "failed" and error is None:
            error = f"OpenTalos stream ended without a terminal event in turn {index}"

        return TurnResult(
            index=index,
            instruction=instruction,
            reply=reply,
            status=status,
            latency_ms=_elapsed_ms(started),
            usage=usage,
            tool_calls=tool_calls,
            error=error,
            timed_out=timed_out,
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


def _finish_tool_call(
    calls: list[ToolCallSummary],
    event: dict[str, Any],
    *,
    turn_index: int,
) -> None:
    call_id = _optional_str(event.get("call_id"))
    name = str(event.get("name") or "unknown")
    match = next(
        (
            call
            for call in reversed(calls)
            if call.ok is None
            and call.turn_index == turn_index
            and call.name == name
            and (call_id is None or call.call_id == call_id)
        ),
        None,
    )
    if match is None:
        calls.append(
            ToolCallSummary(
                turn_index=turn_index,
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


def _merge_usage(target: dict[str, Any], source: dict[str, Any]) -> None:
    for key, value in source.items():
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            target[key] = target.get(key, 0) + value
        elif key not in target:
            target[key] = value
