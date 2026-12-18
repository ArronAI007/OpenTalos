"""OpenAI-compatible transparent capture proxy for Agent Lightning harnesses.

The proxy forwards model requests without changing their semantics. Successful
completions are grouped into canonical AgentRL episodes and submitted to the
control plane when the harness explicitly finishes a session.

Run it next to the harness:

    AGENTRL_CAPTURE_RUN_ID=... \
    AGENTRL_CONTROL_PLANE_URL=http://127.0.0.1:8420 \
    AGENTRL_UPSTREAM_BASE_URL=http://127.0.0.1:8000/v1 \
    AGENTRL_TOKENIZER_URL=http://127.0.0.1:8000 \
    python -m capture_proxy
"""

from __future__ import annotations

import asyncio
import json
import os
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from typing import Any, AsyncIterator

import httpx
from fastapi import FastAPI, Header, HTTPException, Request
from fastapi.responses import JSONResponse, Response, StreamingResponse
from pydantic import BaseModel, Field

from domain import Episode, TraceStep


def _env(name: str, default: str | None = None) -> str | None:
    value = os.environ.get(name)
    return value.strip() if value and value.strip() else default


@dataclass(frozen=True)
class CaptureProxyConfig:
    capture_run_id: str
    control_plane_url: str
    upstream_base_url: str
    tokenizer_url: str
    upstream_api_key: str | None = None
    tokenizer_api_key: str | None = None
    agent_id: str | None = None
    default_task_id: str = "default"
    request_timeout_seconds: float = 120.0

    @classmethod
    def from_env(cls) -> "CaptureProxyConfig":
        capture_run_id = _env("AGENTRL_CAPTURE_RUN_ID") or ""
        upstream_base_url = _env("AGENTRL_UPSTREAM_BASE_URL")
        dynamic = _env("AGENTRL_DYNAMIC_CAPTURE") == "1" or _env(
            "AGENTRL_DYNAMIC_CAPTURE_PROXY"
        ) == "1"
        if not capture_run_id and not dynamic:
            raise ValueError("AGENTRL_CAPTURE_RUN_ID is required")
        if not upstream_base_url:
            raise ValueError("AGENTRL_UPSTREAM_BASE_URL is required")
        return cls(
            capture_run_id=capture_run_id,
            control_plane_url=(
                _env("AGENTRL_CONTROL_PLANE_URL") or "http://127.0.0.1:8420"
            ).rstrip("/"),
            upstream_base_url=upstream_base_url.rstrip("/"),
            tokenizer_url=(
                _env("AGENTRL_TOKENIZER_URL") or upstream_base_url
            ).rstrip("/"),
            upstream_api_key=_env("AGENTRL_UPSTREAM_API_KEY"),
            tokenizer_api_key=(
                _env("AGENTRL_TOKENIZER_API_KEY") or _env("AGENTRL_UPSTREAM_API_KEY")
            ),
            agent_id=_env("AGENTRL_AGENT_ID"),
            default_task_id=_env("AGENTRL_DEFAULT_TASK_ID") or "default",
            request_timeout_seconds=float(
                _env("AGENTRL_CAPTURE_TIMEOUT_SECONDS") or "120"
            ),
        )


class TokenizerError(RuntimeError):
    pass


class Tokenizer:
    """Small adapter for the vLLM-compatible ``/tokenize`` endpoint."""

    def __init__(
        self,
        *,
        url: str,
        api_key: str | None,
        timeout_seconds: float,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self.url = url.rstrip("/")
        self.api_key = api_key
        self._client = httpx.AsyncClient(
            timeout=timeout_seconds,
            transport=transport,
        )

    async def aclose(self) -> None:
        await self._client.aclose()

    def _local(self) -> bool:
        return self.url.strip().lower() in {"", "local", "none"}

    async def tokenize_messages(
        self, model: str, messages: list[dict[str, Any]]
    ) -> list[int]:
        if self._local():
            return _local_tokens(
                json.dumps(messages, ensure_ascii=False, sort_keys=True)
            )
        try:
            result = await self._request({"model": model, "messages": messages})
        except TokenizerError:
            if _env("AGENTRL_TOKENIZER_FALLBACK_LOCAL") != "1":
                raise
            return _local_tokens(
                json.dumps(messages, ensure_ascii=False, sort_keys=True)
            )
        return _extract_token_ids(result)

    async def tokenize_text(
        self, model: str, text: str, *, add_special_tokens: bool = False
    ) -> list[int]:
        if self._local():
            return _local_tokens(text)
        try:
            result = await self._request(
                {
                    "model": model,
                    "prompt": text,
                    "add_special_tokens": add_special_tokens,
                }
            )
        except TokenizerError:
            if _env("AGENTRL_TOKENIZER_FALLBACK_LOCAL") != "1":
                raise
            return _local_tokens(text)
        return _extract_token_ids(result)

    async def _request(self, payload: dict[str, Any]) -> dict[str, Any]:
        headers = {"Content-Type": "application/json"}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"
        try:
            response = await self._client.post(
                f"{self.url}/tokenize",
                json=payload,
                headers=headers,
            )
            response.raise_for_status()
            body = response.json()
        except (httpx.HTTPError, ValueError) as error:
            raise TokenizerError(f"tokenizer request failed: {error}") from error
        if not isinstance(body, dict):
            raise TokenizerError("tokenizer response must be a JSON object")
        return body


@dataclass
class CaptureSession:
    session_id: str
    task_id: str
    agent_id: str | None
    capture_run_id: str = ""
    steps: list[TraceStep] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
    metadata: dict[str, Any] = field(default_factory=dict)
    next_index: int = 0


class CaptureProxyCore:
    """Transport-independent capture state and control-plane submission."""

    def __init__(
        self,
        *,
        config: CaptureProxyConfig,
        tokenizer: Tokenizer,
        control_client: httpx.AsyncClient,
    ) -> None:
        self.config = config
        self.tokenizer = tokenizer
        self.control_client = control_client
        self._sessions: dict[str, CaptureSession] = {}
        self._lock = asyncio.Lock()

    def status(self) -> dict[str, Any]:
        return {
            "capture_run_id": self.config.capture_run_id,
            "sessions": [
                {
                    "session_id": session.session_id,
                    "task_id": session.task_id,
                    "steps": len(session.steps),
                    "errors": list(session.errors),
                }
                for session in self._sessions.values()
            ],
        }

    def record_error(
        self,
        *,
        session_id: str,
        task_id: str | None,
        message: str,
    ) -> None:
        session = self._sessions.get(session_id)
        if session is None:
            session = CaptureSession(
                session_id=session_id,
                task_id=task_id or self.config.default_task_id,
                agent_id=self.config.agent_id,
            )
            self._sessions[session_id] = session
        session.errors.append(message)

    async def record_completion(
        self,
        *,
        request_payload: dict[str, Any],
        response_payload: dict[str, Any],
        tracking: dict[str, str | None],
    ) -> None:
        session_id = tracking.get("session_id") or "default"
        task_id = (
            tracking.get("task_id")
            or self.config.default_task_id
        )
        async with self._lock:
            session = self._sessions.get(session_id)
            if session is None:
                session = CaptureSession(
                    session_id=session_id,
                    task_id=task_id,
                    agent_id=tracking.get("agent_id") or self.config.agent_id,
                    capture_run_id=(
                        tracking.get("capture_run_id")
                        or self.config.capture_run_id
                    ),
                )
                self._sessions[session_id] = session
            elif tracking.get("capture_run_id"):
                session.capture_run_id = str(tracking["capture_run_id"])
            step_index = session.next_index
            session.next_index += 1
        try:
            step = await self._build_step(
                request_payload=request_payload,
                response_payload=response_payload,
                tracking=tracking,
                index=step_index,
            )
        except (TokenizerError, KeyError, TypeError, ValueError) as error:
            session.errors.append(str(error))
            return
        async with self._lock:
            session.steps.append(step)
            session.task_id = task_id

    async def finish_session(
        self,
        *,
        session_id: str,
        task_id: str | None,
        final_reward: float,
        status: str,
        metadata: dict[str, Any] | None = None,
        capture_run_id: str | None = None,
    ) -> dict[str, Any]:
        source = self._sessions.get(session_id)
        if source is None or not source.steps:
            raise TokenizerError("capture session has no trainable steps")
        run_id = capture_run_id or source.capture_run_id or self.config.capture_run_id
        if not run_id:
            raise TokenizerError(
                "capture_run_id is required for dynamic capture proxy sessions"
            )
        episode = Episode(
            task_id=task_id or source.task_id,
            agent_id=source.agent_id,
            model_id=str(
                source.metadata.get("model_id")
                or next(
                    (
                        step.metadata.get("model_id")
                        for step in source.steps
                        if step.metadata.get("model_id")
                    ),
                    None,
                )
                or ""
            )
            or None,
            status=status,  # type: ignore[arg-type]
            steps=source.steps,
            final_reward=final_reward,
            metadata={
                **(source.metadata if metadata is None else metadata),
                "capture_proxy": {
                    "session_id": session_id,
                    "upstream_base_url": self.config.upstream_base_url,
                    "record_errors": list(source.errors),
                },
            },
        )
        endpoint = (
            f"{self.config.control_plane_url}/capture-runs/"
            f"{run_id}/episodes"
        )
        try:
            response = await self.control_client.post(
                endpoint,
                json={"episodes": [episode.model_dump(mode="json")]},
            )
            response.raise_for_status()
        except httpx.HTTPError as error:
            raise TokenizerError(f"episode ingestion failed: {error}") from error
        async with self._lock:
            self._sessions.pop(session_id, None)
        return {
            "episode_id": episode.id,
            "step_count": len(episode.steps),
            "final_reward": episode.final_reward,
            "record_errors": list(source.errors),
        }

    async def _build_step(
        self,
        *,
        request_payload: dict[str, Any],
        response_payload: dict[str, Any],
        tracking: dict[str, str | None],
        index: int,
    ) -> TraceStep:
        model = str(request_payload.get("model") or "")
        prompt_token_ids = _prompt_token_ids(
            request_payload,
            response_payload,
            tracking,
        )
        completion_text, completion_token_ids, logprobs = _completion_tokens(
            response_payload
        )
        if not prompt_token_ids:
            messages = request_payload.get("messages")
            if not isinstance(messages, list):
                raise TokenizerError("chat request has no messages list")
            prompt_token_ids = await self.tokenizer.tokenize_messages(model, messages)
        if not completion_token_ids:
            if not completion_text:
                raise TokenizerError("completion has no text or token_ids")
            completion_token_ids = await self.tokenizer.tokenize_text(
                model, completion_text
            )
        if logprobs and len(logprobs) != len(completion_token_ids):
            logprobs = []
        if not prompt_token_ids:
            raise TokenizerError("tokenizer returned no prompt token ids")
        if not completion_token_ids:
            raise TokenizerError("tokenizer returned no completion token ids")
        step_index = (
            int(tracking["step_index"])
            if tracking.get("step_index") is not None
            else index
        )
        return TraceStep(
            index=step_index,
            prompt_token_ids=prompt_token_ids,
            completion_token_ids=completion_token_ids,
            logprobs=logprobs,
            tool_name=tracking.get("tool_name"),
            tool_arguments=tracking.get("tool_arguments"),
            observation=tracking.get("observation"),
            metadata={
                "model_id": model,
                "finish_reason": _finish_reason(response_payload),
                "usage": response_payload.get("usage"),
                "request_id": tracking.get("request_id"),
                "request_messages": request_payload.get("messages"),
                "completion_text": completion_text,
                "tools": request_payload.get("tools"),
            },
        )


class FinishSessionRequest(BaseModel):
    session_id: str = "default"
    task_id: str | None = None
    final_reward: float
    status: str = "completed"
    capture_run_id: str | None = None
    metadata: dict[str, Any] = Field(default_factory=dict)


def create_app(
    *,
    config: CaptureProxyConfig | None = None,
    upstream_transport: httpx.AsyncBaseTransport | None = None,
    tokenizer_transport: httpx.AsyncBaseTransport | None = None,
    control_transport: httpx.AsyncBaseTransport | None = None,
) -> FastAPI:
    config = config or CaptureProxyConfig.from_env()
    tokenizer = Tokenizer(
        url=config.tokenizer_url,
        api_key=config.tokenizer_api_key,
        timeout_seconds=config.request_timeout_seconds,
        transport=tokenizer_transport,
    )
    control_client = httpx.AsyncClient(
        timeout=config.request_timeout_seconds,
        transport=control_transport,
    )
    upstream = httpx.AsyncClient(
        base_url=config.upstream_base_url,
        timeout=config.request_timeout_seconds,
        transport=upstream_transport,
    )
    core = CaptureProxyCore(
        config=config,
        tokenizer=tokenizer,
        control_client=control_client,
    )
    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        yield
        await upstream.aclose()
        await tokenizer.aclose()
        await control_client.aclose()

    app = FastAPI(
        title="OpenTalos Agent Lightning Capture Proxy",
        lifespan=lifespan,
    )
    app.state.config = config
    app.state.core = core
    app.state.upstream = upstream
    app.state.tokenizer = tokenizer
    app.state.control_client = control_client

    @app.get("/health")
    async def health() -> dict[str, Any]:
        return {
            "status": "ok",
            "capture_run_id": config.capture_run_id or "dynamic",
            "dynamic": not bool(config.capture_run_id),
            "upstream_base_url": config.upstream_base_url,
        }

    @app.get("/agentrl/status")
    async def capture_status() -> dict[str, Any]:
        return core.status()

    async def _finish(
        body: FinishSessionRequest, capture_run_id: str | None = None
    ) -> dict[str, Any]:
        if body.status not in {"completed", "failed", "cancelled"}:
            raise HTTPException(400, "status must be completed, failed or cancelled")
        try:
            return await core.finish_session(
                session_id=body.session_id,
                task_id=body.task_id,
                final_reward=body.final_reward,
                status=body.status,
                metadata=body.metadata,
                capture_run_id=body.capture_run_id or capture_run_id,
            )
        except TokenizerError as error:
            raise HTTPException(409, str(error)) from error

    @app.post("/agentrl/sessions/finish")
    async def finish_session(body: FinishSessionRequest) -> dict[str, Any]:
        return await _finish(body)

    @app.post("/capture-runs/{capture_run_id}/agentrl/sessions/finish")
    async def finish_session_for_run(
        capture_run_id: str, body: FinishSessionRequest
    ) -> dict[str, Any]:
        return await _finish(body, capture_run_id)

    async def _proxy(path: str, request: Request, capture_run_id: str | None) -> Response:
        tracking = _tracking_headers(request.headers)
        if capture_run_id:
            tracking["capture_run_id"] = capture_run_id
        body = await request.body()
        if path == "chat/completions":
            try:
                payload = json.loads(body) if body else {}
            except json.JSONDecodeError as error:
                raise HTTPException(400, "request body must be JSON") from error
            if not isinstance(payload, dict):
                raise HTTPException(400, "request body must be a JSON object")
            return await _proxy_chat_completion(
                request=request,
                path=path,
                payload=payload,
                tracking=tracking,
                upstream=upstream,
                core=core,
            )
        return await _proxy_response(
            request=request,
            path=path,
            body=body,
            upstream=upstream,
        )

    @app.api_route(
        "/v1/{path:path}",
        methods=["GET", "POST", "PUT", "PATCH", "DELETE"],
    )
    async def proxy(path: str, request: Request) -> Response:
        return await _proxy(path, request, None)

    @app.api_route(
        "/capture-runs/{capture_run_id}/v1/{path:path}",
        methods=["GET", "POST", "PUT", "PATCH", "DELETE"],
    )
    async def proxy_for_run(
        capture_run_id: str, path: str, request: Request
    ) -> Response:
        return await _proxy(path, request, capture_run_id)

    return app


async def _proxy_chat_completion(
    *,
    request: Request,
    path: str,
    payload: dict[str, Any],
    tracking: dict[str, str | None],
    upstream: httpx.AsyncClient,
    core: CaptureProxyCore,
) -> Response:
    stream = payload.get("stream") is True
    headers = _upstream_headers(request.headers, core.config.upstream_api_key)
    request_headers = {
        name: value
        for name, value in headers.items()
        if not name.lower().startswith("x-agentrl-")
    }
    request_headers["Accept-Encoding"] = "identity"
    try:
        response = await upstream.send(
            upstream.build_request(
                "POST",
                f"/{path}",
                json=payload,
                headers=request_headers,
            ),
            stream=stream,
        )
    except httpx.HTTPError as error:
        raise HTTPException(502, f"upstream request failed: {error}") from error
    if response.status_code >= 400:
        content = await response.aread()
        await response.aclose()
        return Response(
            content=content,
            status_code=response.status_code,
            headers=_response_headers(response),
        )
    if not stream:
        content = await response.aread()
        await response.aclose()
        try:
            parsed = json.loads(content)
            if isinstance(parsed, dict):
                await core.record_completion(
                    request_payload=payload,
                    response_payload=parsed,
                    tracking=tracking,
                )
        except (json.JSONDecodeError, TokenizerError) as error:
            _record_transport_error(core, tracking, str(error))
        return Response(
            content=content,
            status_code=response.status_code,
            headers=_response_headers(response),
        )

    aggregator = _StreamAggregator()

    async def stream_body() -> AsyncIterator[bytes]:
        try:
            async def chunks() -> AsyncIterator[bytes]:
                if response.is_stream_consumed:
                    yield response.content
                    return
                async for chunk in response.aiter_raw():
                    yield chunk

            async for chunk in chunks():
                aggregator.feed(chunk)
                yield chunk
        finally:
            await response.aclose()
            try:
                completed = aggregator.response_payload()
                if completed is not None:
                    await core.record_completion(
                        request_payload=payload,
                        response_payload=completed,
                        tracking=tracking,
                    )
            except (TokenizerError, ValueError) as error:
                _record_transport_error(core, tracking, str(error))

    return StreamingResponse(
        stream_body(),
        status_code=response.status_code,
        media_type=response.headers.get("content-type", "text/event-stream"),
        headers=_response_headers(response),
    )


async def _proxy_response(
    *,
    request: Request,
    path: str,
    body: bytes,
    upstream: httpx.AsyncClient,
) -> Response:
    headers = _upstream_headers(request.headers, None)
    try:
        response = await upstream.request(
            request.method,
            f"/{path}",
            content=body or None,
            headers={
                name: value
                for name, value in headers.items()
                if not name.lower().startswith("x-agentrl-")
            },
        )
    except httpx.HTTPError as error:
        raise HTTPException(502, f"upstream request failed: {error}") from error
    return Response(
        content=response.content,
        status_code=response.status_code,
        headers=_response_headers(response),
    )


class _StreamAggregator:
    def __init__(self) -> None:
        self._buffer = b""
        self._content: list[str] = []
        self._tool_calls: dict[int, dict[str, Any]] = {}
        self._logprobs: list[float] = []
        self._token_ids: list[int] = []
        self._finish_reason: str | None = None
        self._usage: dict[str, Any] | None = None
        self._model: str | None = None

    def feed(self, chunk: bytes) -> None:
        self._buffer += chunk
        while b"\n" in self._buffer:
            line, self._buffer = self._buffer.split(b"\n", 1)
            self._consume_line(line.rstrip(b"\r"))

    def _consume_line(self, line: bytes) -> None:
        if not line.startswith(b"data:"):
            return
        data = line[5:].strip()
        if not data or data == b"[DONE]":
            return
        try:
            event = json.loads(data)
        except json.JSONDecodeError:
            return
        if not isinstance(event, dict):
            return
        self._model = str(event.get("model") or self._model or "") or None
        if isinstance(event.get("usage"), dict):
            self._usage = event["usage"]
        choices = event.get("choices")
        if not isinstance(choices, list) or not choices:
            return
        choice = choices[0]
        if not isinstance(choice, dict):
            return
        self._finish_reason = choice.get("finish_reason") or self._finish_reason
        delta = choice.get("delta")
        if isinstance(delta, dict):
            content = delta.get("content")
            if isinstance(content, str):
                self._content.append(content)
            for call in delta.get("tool_calls") or []:
                if not isinstance(call, dict):
                    continue
                index = int(call.get("index") or 0)
                target = self._tool_calls.setdefault(
                    index,
                    {
                        "id": call.get("id"),
                        "type": call.get("type") or "function",
                        "function": {"name": "", "arguments": ""},
                    },
                )
                function = call.get("function")
                if isinstance(function, dict):
                    target["function"]["name"] += str(function.get("name") or "")
                    target["function"]["arguments"] += str(
                        function.get("arguments") or ""
                    )
        logprobs = choice.get("logprobs")
        if isinstance(logprobs, dict):
            for item in logprobs.get("content") or []:
                if not isinstance(item, dict):
                    continue
                if isinstance(item.get("logprob"), (int, float)):
                    self._logprobs.append(float(item["logprob"]))
                if isinstance(item.get("token_id"), int):
                    self._token_ids.append(item["token_id"])
        if isinstance(choice.get("token_ids"), list):
            self._token_ids = [int(value) for value in choice["token_ids"]]

    def response_payload(self) -> dict[str, Any] | None:
        content = "".join(self._content)
        tool_calls = [
            self._tool_calls[index] for index in sorted(self._tool_calls)
        ]
        if not content and not tool_calls:
            return None
        message: dict[str, Any] = {
            "role": "assistant",
            "content": content or None,
        }
        if tool_calls:
            message["tool_calls"] = tool_calls
        result: dict[str, Any] = {
            "model": self._model,
            "choices": [
                {
                    "message": message,
                    "finish_reason": self._finish_reason,
                    "logprobs": {"content": [{"logprob": value} for value in self._logprobs]}
                    if self._logprobs
                    else None,
                }
            ],
        }
        if self._token_ids:
            result["choices"][0]["token_ids"] = self._token_ids
        if self._usage:
            result["usage"] = self._usage
        return result


def _record_transport_error(
    core: CaptureProxyCore,
    tracking: dict[str, str | None],
    message: str,
) -> None:
    session_id = tracking.get("session_id") or "default"
    core.record_error(
        session_id=session_id,
        task_id=tracking.get("task_id"),
        message=f"response capture failed: {message}",
    )


def _tracking_headers(headers: Any) -> dict[str, str | None]:
    return {
        "session_id": headers.get("x-agentrl-session-id") or "default",
        "task_id": headers.get("x-agentrl-task-id"),
        "agent_id": headers.get("x-agentrl-agent-id"),
        "step_index": headers.get("x-agentrl-step-index"),
        "prompt_token_ids": headers.get("x-agentrl-prompt-token-ids"),
        "tool_name": headers.get("x-agentrl-tool-name"),
        "tool_arguments": headers.get("x-agentrl-tool-arguments"),
        "observation": headers.get("x-agentrl-observation"),
        "request_id": headers.get("x-request-id"),
        "capture_run_id": headers.get("x-agentrl-capture-run-id"),
    }


def _upstream_headers(headers: Any, api_key: str | None) -> dict[str, str]:
    blocked = {
        "authorization",
        "content-length",
        "host",
        "connection",
        "accept-encoding",
    }
    result = {
        name: value
        for name, value in headers.items()
        if name.lower() not in blocked
        and not name.lower().startswith("x-agentrl-")
    }
    if api_key:
        result["Authorization"] = f"Bearer {api_key}"
    return result


def _response_headers(response: httpx.Response) -> dict[str, str]:
    blocked = {
        "content-length",
        "content-encoding",
        "transfer-encoding",
        "connection",
        "set-cookie",
    }
    return {
        name: value
        for name, value in response.headers.items()
        if name.lower() not in blocked
    }


def _local_tokens(text: str) -> list[int]:
    """Deterministic byte-level token IDs for offline desktop capture demos."""
    return [int(value) for value in text.encode("utf-8")] or [0]


def _extract_token_ids(body: dict[str, Any]) -> list[int]:
    for key in ("token_ids", "tokens"):
        value = body.get(key)
        if isinstance(value, list):
            try:
                return [int(token) for token in value]
            except (TypeError, ValueError):
                continue
    raise TokenizerError("tokenizer response has no integer token_ids or tokens")


def _prompt_token_ids(
    request_payload: dict[str, Any],
    response_payload: dict[str, Any],
    tracking: dict[str, str | None],
) -> list[int]:
    candidates = [
        response_payload.get("prompt_token_ids"),
        request_payload.get("prompt_token_ids"),
    ]
    choices = response_payload.get("choices")
    if isinstance(choices, list) and choices and isinstance(choices[0], dict):
        candidates.append(choices[0].get("prompt_token_ids"))
    raw_header = tracking.get("prompt_token_ids")
    if raw_header:
        try:
            candidates.append(json.loads(raw_header))
        except json.JSONDecodeError:
            pass
    for candidate in candidates:
        if isinstance(candidate, list):
            try:
                return [int(token) for token in candidate]
            except (TypeError, ValueError):
                continue
    return []


def _completion_tokens(
    response_payload: dict[str, Any],
) -> tuple[str, list[int], list[float]]:
    choices = response_payload.get("choices")
    if not isinstance(choices, list) or not choices or not isinstance(choices[0], dict):
        return "", [], []
    choice = choices[0]
    token_ids: list[int] = []
    if isinstance(choice.get("token_ids"), list):
        token_ids = [int(value) for value in choice["token_ids"]]
    message = choice.get("message")
    text = ""
    if isinstance(message, dict):
        content = message.get("content")
        if isinstance(content, str):
            text = content
        elif isinstance(content, list):
            text = "".join(
                str(item.get("text") or "")
                for item in content
                if isinstance(item, dict)
            )
        if message.get("tool_calls"):
            text = json.dumps(
                message["tool_calls"],
                ensure_ascii=False,
                sort_keys=True,
                separators=(",", ":"),
            )
    logprobs: list[float] = []
    logprob_body = choice.get("logprobs")
    if isinstance(logprob_body, dict):
        for item in logprob_body.get("content") or []:
            if not isinstance(item, dict):
                continue
            if isinstance(item.get("token_id"), int):
                token_ids.append(item["token_id"])
            if isinstance(item.get("logprob"), (int, float)):
                logprobs.append(float(item["logprob"]))
            elif isinstance(item.get("token"), str) and not text:
                text += item["token"]
    return text, token_ids, logprobs


def _finish_reason(response_payload: dict[str, Any]) -> str | None:
    choices = response_payload.get("choices")
    if isinstance(choices, list) and choices and isinstance(choices[0], dict):
        value = choices[0].get("finish_reason")
        return str(value) if value is not None else None
    return None


def main() -> None:
    import uvicorn

    uvicorn.run(
        "capture_proxy:app",
        host=os.environ.get("AGENTRL_CAPTURE_PROXY_HOST", "127.0.0.1"),
        port=int(os.environ.get("AGENTRL_CAPTURE_PROXY_PORT", "8423")),
        reload=False,
    )


app = (
    create_app()
    if _env("AGENTRL_CAPTURE_RUN_ID")
    or _env("AGENTRL_DYNAMIC_CAPTURE") == "1"
    or _env("AGENTRL_DYNAMIC_CAPTURE_PROXY") == "1"
    else None
)


if __name__ == "__main__":
    main()
