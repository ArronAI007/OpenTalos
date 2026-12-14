"""Run a pure LLM (no tools, no agent loop) through the shared eval protocol.

The runner sends the task turns as a plain chat conversation to an
OpenAI-compatible ``/chat/completions`` or Anthropic ``/messages`` endpoint,
records latency and token usage per turn, and hands the final reply to the same
deterministic graders as every other target.
"""

from __future__ import annotations

import asyncio
import time
from collections.abc import Callable, Sequence
from typing import Any
from uuid import uuid4

import httpx

from .domain import (
    AgentTurnResult,
    EvalRun,
    EvalTask,
    EvaluationTarget,
    TurnResult,
)
from .runner import run_evaluation_task
from .targets import (
    LLM_DEFAULT_BASE_URLS,
    LlmConfigError,
    resolve_api_key,
    resolve_llm_target,
)
from .workspace import Workspace

DEFAULT_MAX_TOKENS = 1024
DEFAULT_REQUEST_TIMEOUT = 120.0


class LlmRequestError(RuntimeError):
    """One model call failed; ``timed_out`` separates clock from server errors."""

    def __init__(self, message: str, *, timed_out: bool = False) -> None:
        super().__init__(message)
        self.timed_out = timed_out


class LlmClient:
    """Minimal chat client for the two wire protocols LLM benchmarks need."""

    def __init__(
        self,
        target: EvaluationTarget,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        if target.kind != "llm":
            raise LlmConfigError("LlmClient requires an llm target")
        self.target = target
        self.provider = target.provider or "openai-compatible"
        self.model = (target.model or "").strip()
        self.api_key, self.key_env = resolve_api_key(target)
        if not self.api_key:
            raise LlmConfigError(
                f"缺少 API Key：请设置环境变量 {self.key_env}（或写入 .env）"
            )
        self.base_url = (
            target.base_url or LLM_DEFAULT_BASE_URLS[self.provider]
        ).rstrip("/")
        self.transport = transport

    async def complete(
        self,
        messages: Sequence[dict[str, str]],
        *,
        timeout: float,
    ) -> tuple[str, dict[str, Any]]:
        if self.provider == "anthropic":
            return await self._complete_anthropic(messages, timeout=timeout)
        return await self._complete_openai(messages, timeout=timeout)

    async def _complete_openai(
        self,
        messages: Sequence[dict[str, str]],
        *,
        timeout: float,
    ) -> tuple[str, dict[str, Any]]:
        payload: dict[str, Any] = {
            "model": self.model,
            "messages": list(messages),
            "stream": False,
        }
        # Omit temperature unless configured: some providers (e.g. kimi-k3)
        # reject any value other than their fixed default with HTTP 400.
        if self.target.temperature is not None:
            payload["temperature"] = self.target.temperature
        max_tokens = self.target.max_tokens or DEFAULT_MAX_TOKENS
        payload["max_tokens"] = max_tokens
        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
        }
        url = f"{self.base_url}/chat/completions"
        data = await self._post(url, payload, headers, timeout=timeout)
        choices = data.get("choices") if isinstance(data.get("choices"), list) else []
        message = {}
        if choices and isinstance(choices[0], dict):
            message = choices[0].get("message") or {}
        content = message.get("content")
        text = _content_text(content)
        usage = data.get("usage") if isinstance(data.get("usage"), dict) else {}
        model = str(data.get("model") or self.model)
        return text, {
            "model": model,
            "prompt_tokens": _int(usage.get("prompt_tokens")),
            "completion_tokens": _int(usage.get("completion_tokens")),
            "total_tokens": _int(usage.get("total_tokens"))
            or _int(usage.get("prompt_tokens")) + _int(usage.get("completion_tokens")),
        }

    async def _complete_anthropic(
        self,
        messages: Sequence[dict[str, str]],
        *,
        timeout: float,
    ) -> tuple[str, dict[str, Any]]:
        system_parts: list[str] = []
        conversation: list[dict[str, str]] = []
        for message in messages:
            if message.get("role") == "system":
                if message.get("content"):
                    system_parts.append(str(message["content"]))
                continue
            conversation.append(
                {"role": message.get("role") or "user", "content": message.get("content") or ""}
            )
        payload: dict[str, Any] = {
            "model": self.model,
            "messages": conversation,
            "max_tokens": self.target.max_tokens or DEFAULT_MAX_TOKENS,
        }
        if system_parts:
            payload["system"] = "\n\n".join(system_parts)
        if self.target.temperature is not None:
            payload["temperature"] = min(1.0, max(0.0, float(self.target.temperature)))
        headers = {
            "x-api-key": self.api_key,
            "anthropic-version": "2023-06-01",
            "Content-Type": "application/json",
        }
        url = (
            f"{self.base_url}/messages"
            if self.base_url.endswith("/v1")
            else f"{self.base_url}/v1/messages"
        )
        data = await self._post(url, payload, headers, timeout=timeout)
        blocks = data.get("content") if isinstance(data.get("content"), list) else []
        text = "".join(
            str(block.get("text") or "")
            for block in blocks
            if isinstance(block, dict) and block.get("type") == "text"
        )
        usage = data.get("usage") if isinstance(data.get("usage"), dict) else {}
        prompt_tokens = _int(usage.get("input_tokens"))
        completion_tokens = _int(usage.get("output_tokens"))
        return text, {
            "model": str(data.get("model") or self.model),
            "prompt_tokens": prompt_tokens,
            "completion_tokens": completion_tokens,
            "total_tokens": prompt_tokens + completion_tokens,
        }

    async def _post(
        self,
        url: str,
        payload: dict[str, Any],
        headers: dict[str, str],
        *,
        timeout: float,
    ) -> dict[str, Any]:
        budget = max(0.001, min(float(timeout), DEFAULT_REQUEST_TIMEOUT * 60))
        try:
            async with httpx.AsyncClient(
                timeout=budget,
                transport=self.transport,
            ) as client:
                response = await client.post(url, json=payload, headers=headers)
        except httpx.TimeoutException as error:
            raise LlmRequestError(
                f"model request exceeded {budget:g}s", timed_out=True
            ) from error
        except httpx.HTTPError as error:
            raise LlmRequestError(f"模型请求失败：{error}") from error
        if response.status_code >= 400:
            body = response.text[:400].replace("\n", " ").strip()
            raise LlmRequestError(
                f"模型端点返回 HTTP {response.status_code}：{body or 'no body'}"
            )
        try:
            data = response.json()
        except ValueError as error:
            raise LlmRequestError("模型端点返回了非 JSON 响应") from error
        if not isinstance(data, dict):
            raise LlmRequestError("模型端点返回了非对象 JSON")
        return data


class LlmRunner:
    """Evaluate one pure-LLM target across a task's turns."""

    def __init__(
        self,
        target: EvaluationTarget,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
        client_factory: Callable[[EvaluationTarget], Any] | None = None,
    ) -> None:
        if target.kind != "llm":
            raise ValueError("LlmRunner requires an llm target")
        self.target = target
        self.transport = transport
        self.client_factory = client_factory

    async def run(self, task: EvalTask) -> EvalRun:
        resolved = resolve_llm_target(self.target)

        async def execute(
            workspace: Workspace,
            turns: Sequence[str],
            timeout_seconds: float,
        ) -> AgentTurnResult:
            return await self._execute(
                resolved,
                turns,
                timeout_seconds=timeout_seconds,
            )

        return await run_evaluation_task(
            task,
            execute,
            adapter="llm-http-v1",
            base_url=resolved.base_url or LLM_DEFAULT_BASE_URLS[
                resolved.provider or "openai-compatible"
            ],
            target=resolved,
            model_name=resolved.model,
        )

    async def _execute(
        self,
        target: EvaluationTarget,
        turns: Sequence[str],
        *,
        timeout_seconds: float,
    ) -> AgentTurnResult:
        started = time.monotonic()
        session_id = f"llm:{target.target_id}:{uuid4().hex}"
        try:
            client = (
                self.client_factory(target)
                if self.client_factory is not None
                else LlmClient(target, transport=self.transport)
            )
        except LlmConfigError as error:
            return AgentTurnResult(
                task_id="",
                session_id=session_id,
                status="failed",
                latency_ms=_elapsed_ms(started),
                error=str(error),
            )
        messages: list[dict[str, str]] = []
        if target.system_prompt:
            messages.append({"role": "system", "content": target.system_prompt})
        turn_results: list[TurnResult] = []
        total_usage: dict[str, Any] = {
            "model": client.model,
            "prompt_tokens": 0,
            "completion_tokens": 0,
            "total_tokens": 0,
        }
        reply: str | None = None
        for index, instruction in enumerate(turns):
            remaining = timeout_seconds - (time.monotonic() - started)
            if remaining <= 0:
                turn_results.append(
                    TurnResult(
                        index=index,
                        instruction=instruction,
                        status="failed",
                        latency_ms=0,
                        timed_out=True,
                        error=f"model call exceeded {timeout_seconds:g}s",
                    )
                )
                return AgentTurnResult(
                    task_id="",
                    session_id=session_id,
                    reply=reply,
                    status="failed",
                    latency_ms=_elapsed_ms(started),
                    usage=total_usage,
                    turns=turn_results,
                    error=f"model call exceeded {timeout_seconds:g}s",
                    timed_out=True,
                )
            messages.append({"role": "user", "content": instruction})
            turn_started = time.monotonic()
            try:
                text, usage = await client.complete(messages, timeout=remaining)
            except LlmRequestError as error:
                turn_results.append(
                    TurnResult(
                        index=index,
                        instruction=instruction,
                        status="failed",
                        latency_ms=_elapsed_ms(turn_started),
                        timed_out=error.timed_out,
                        error=str(error),
                    )
                )
                return AgentTurnResult(
                    task_id="",
                    session_id=session_id,
                    reply=reply,
                    status="failed",
                    latency_ms=_elapsed_ms(started),
                    usage=total_usage,
                    turns=turn_results,
                    error=str(error),
                    timed_out=error.timed_out,
                )
            messages.append({"role": "assistant", "content": text})
            reply = text
            for key in ("prompt_tokens", "completion_tokens", "total_tokens"):
                total_usage[key] = int(total_usage.get(key) or 0) + _int(usage.get(key))
            if usage.get("model"):
                total_usage["model"] = usage["model"]
            turn_results.append(
                TurnResult(
                    index=index,
                    instruction=instruction,
                    reply=text,
                    status="completed",
                    latency_ms=_elapsed_ms(turn_started),
                    usage=usage,
                )
            )
        return AgentTurnResult(
            task_id="",
            session_id=session_id,
            reply=reply,
            status="completed",
            latency_ms=_elapsed_ms(started),
            usage=total_usage,
            turns=turn_results,
        )


def _content_text(content: Any) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts: list[str] = []
        for item in content:
            if isinstance(item, str):
                parts.append(item)
            elif isinstance(item, dict) and item.get("text") is not None:
                parts.append(str(item["text"]))
        return "".join(parts)
    return ""


def _int(value: object) -> int:
    if isinstance(value, bool):
        return 0
    if isinstance(value, (int, float)):
        return int(value)
    return 0


def _elapsed_ms(started: float) -> int:
    return int((time.monotonic() - started) * 1000)


__all__ = [
    "DEFAULT_MAX_TOKENS",
    "LlmClient",
    "LlmRequestError",
    "LlmRunner",
]
