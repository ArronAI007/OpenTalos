"""Gateway request orchestration, routing, and usage logging."""

from __future__ import annotations

import time
from collections.abc import AsyncIterator
from collections.abc import Callable
from dataclasses import replace
from typing import Any, Protocol

from gateway.middleware import (
    GatewayMiddlewarePipeline,
    transform_chat_sse,
)
from gateway.request_log import GatewayRequestLog
from gateway.routing import RoutingEngine
from gateway.usage import StreamUsageTracker
from core.pricing import estimate_cost
from gateway.inbound_anthropic import (
    anthropic_request_to_chat,
    chat_response_to_anthropic,
)
from gateway.inbound_gemini import (
    chat_response_to_gemini,
    gemini_request_to_chat,
)
from gateway.inbound_responses import (
    chat_response_to_responses,
    responses_request_to_chat,
)
from gateway.streaming import convert_chat_sse
from gateway.upstream import (
    AnthropicUpstream,
    GeminiUpstream,
    GatewayStream,
    MockUpstream,
    OpenAICompatibleUpstream,
    OpenAIResponsesUpstream,
)
from agent_runtime.sessions import SessionStore
from model_platform.control_plane import ControlPlaneStore
from privacy.engine import (
    PrivacyBlockedError,
    PrivacyEngine,
    PrivacyUnavailableError,
)


class Upstream(Protocol):
    async def complete(self, resolved, payload: dict[str, Any]) -> dict[str, Any]: ...

    async def stream(self, resolved, payload: dict[str, Any]) -> GatewayStream: ...


class GatewayService:
    def __init__(
        self,
        store: ControlPlaneStore,
        *,
        upstreams: dict[str, Upstream] | None = None,
        request_log: GatewayRequestLog | None = None,
        privacy: PrivacyEngine | None = None,
        middleware: GatewayMiddlewarePipeline | None = None,
    ) -> None:
        self.store = store
        self.upstreams = {
            "openai-compatible": OpenAICompatibleUpstream(),
            "openai-responses": OpenAIResponsesUpstream(),
            "anthropic": AnthropicUpstream(),
            "gemini": GeminiUpstream(),
            "mock": MockUpstream(),
        }
        self.upstreams.update(upstreams or {})
        self.request_log = request_log or GatewayRequestLog(store.path)
        self.session_store = SessionStore(store.path)
        self.routing = RoutingEngine(store, request_log=self.request_log)
        self.privacy = privacy
        self.middleware = middleware or GatewayMiddlewarePipeline()

    def _cost_for(self, model_id: str, usage: dict[str, Any]) -> tuple[float | None, str]:
        price = self.store.get_model_price(model_id)
        currency = self.store.get_price_currency()
        if price is None:
            env_cost = estimate_cost(model_id, usage)
            if env_cost is not None:
                return env_cost, currency
            from model_platform.pricing import estimate_cost as estimate_default_cost

            return (
                estimate_default_cost(
                    model_id,
                    input_tokens=int(usage.get("prompt_tokens") or 0),
                    output_tokens=int(usage.get("completion_tokens") or 0),
                    cached_tokens=int(usage.get("cached_tokens") or 0),
                    cache_write_tokens=int(usage.get("cache_write_tokens") or 0),
                    reasoning_tokens=int(usage.get("reasoning_tokens") or 0),
                ),
                currency,
            )
        input_tokens = max(0, int(usage.get("prompt_tokens") or 0))
        output_tokens = max(0, int(usage.get("completion_tokens") or 0))
        cached = min(input_tokens, max(0, int(usage.get("cached_tokens") or 0)))
        reasoning = min(output_tokens, max(0, int(usage.get("reasoning_tokens") or 0)))
        input_rate = float(price["input_per_mtok"])
        output_rate = float(price["output_per_mtok"])
        cached_rate = price.get("cached_per_mtok")
        reasoning_rate = price.get("reasoning_per_mtok")
        cost = (
            (input_tokens - cached) * input_rate
            + cached * float(cached_rate if cached_rate is not None else input_rate)
            + (output_tokens - reasoning) * output_rate
            + reasoning * float(reasoning_rate if reasoning_rate is not None else output_rate)
        ) / 1_000_000
        return cost, currency

    def _record_session_usage(
        self,
        correlation: dict[str, str],
        resolved: Any,
        usage: dict[str, Any],
        cost: float | None,
        currency: str,
    ) -> None:
        session_id = correlation.get("session_id")
        if not session_id:
            return
        try:
            self.session_store.record_usage(
                session_id,
                provider=resolved.provider,
                model=resolved.model_id,
                input_tokens=int(usage.get("prompt_tokens") or 0),
                output_tokens=int(usage.get("completion_tokens") or 0),
                cached_tokens=int(usage.get("cached_tokens") or 0),
                reasoning_tokens=int(usage.get("reasoning_tokens") or 0),
                cost_usd=float(cost or 0.0),
                cost_currency=currency,
            )
        except Exception:  # noqa: BLE001 - accounting must not break responses
            pass

    def usage_summary(self) -> dict[str, Any]:
        summary = self.request_log.usage_summary()
        summary["currency"] = self.store.get_price_currency()
        return summary

    def models(self) -> list[dict[str, Any]]:
        from model_platform.app_settings import AppSettingsStore
        from model_platform.model_naming import display_name, sort_models

        settings = AppSettingsStore(self.store).get()
        models: dict[str, dict[str, Any]] = {}
        for model in sort_models(self.store.list_models(), settings):
            public_id = display_name(model["provider"], model["model_id"], settings)
            models.setdefault(
                public_id,
                {
                    "id": public_id,
                    "object": "model",
                    "created": 0,
                    "owned_by": model["provider"],
                    "protocol": model["protocol"],
                    "context_window": model["context_window"],
                    "supports_tools": model["supports_tools"],
                    "supports_thinking": model["supports_thinking"],
                },
            )
        return list(models.values())

    async def _classify_intent(
        self, requested_model: str, payload: dict[str, Any]
    ) -> str | None:
        """Ask the group's intent model to name the turn's intent."""
        if not requested_model.startswith("group/"):
            return None
        group = self.store.get_routing_group(requested_model.removeprefix("group/"))
        if not group or not group.get("intent_model") or not group.get("intents"):
            return None
        prompt = _last_user_text(payload)
        if not prompt:
            return None
        names = [item["name"] for item in group["intents"]]
        try:
            resolved = self.routing.resolver.resolve(group["intent_model"])
            response = await self._upstream(resolved.backend).complete(
                resolved,
                {
                    "messages": [
                        {
                            "role": "system",
                            "content": (
                                "Classify the user's next message into exactly one of these intents: "
                                + ", ".join(names)
                                + ". Reply with the intent name only."
                            ),
                        },
                        {"role": "user", "content": prompt},
                    ],
                    "max_tokens": 12,
                    "temperature": 0,
                },
            )
            content = str(
                response.get("choices", [{}])[0].get("message", {}).get("content", "")
            ).strip().lower()
        except Exception:  # noqa: BLE001 - classifier failure falls back to keywords
            return None
        for name in names:
            if name.casefold() in content:
                return name
        return None

    async def complete(
        self,
        payload: dict[str, Any],
        *,
        client: str | None,
        client_name: str | None = None,
        protocol: str = "openai-chat",
        session_key: str | None = None,
        candidate_filter: Callable[[Any], bool] | None = None,
        correlation: dict[str, str] | None = None,
    ) -> dict[str, Any]:
        started = time.monotonic()
        requested_model = str(payload.get("model") or "")
        canonical = _request_to_chat(payload, protocol)
        reasoning_effort = _reasoning_effort(payload)
        correlation = correlation or {}
        logged = self.request_log.start(
            model_requested=requested_model,
            stream=False,
            client=client,
            client_name=client_name,
            session_id=correlation.get("session_id"),
            turn_id=correlation.get("turn_id"),
            agent_run_id=correlation.get("agent_run_id"),
            parent_request_id=correlation.get("parent_request_id"),
            attempt=int(correlation.get("attempt") or 1),
        )
        attempts: list[dict[str, Any]] = []
        decision = None
        privacy_scope = session_key or logged["id"]
        try:
            context = _middleware_context(logged, client=client, protocol=protocol)
            canonical = await self.middleware.before_request(canonical, context)
            if self.privacy is not None:
                canonical = self.privacy.mask_payload(
                    canonical,
                    scope=privacy_scope,
                    request_id=logged["id"],
                ).payload
            decision = self.routing.decide(
                requested_model,
                session_key=session_key,
                prompt=_last_user_text(canonical),
                intent=await self._classify_intent(requested_model, canonical),
            )
            if candidate_filter is not None:
                decision = replace(
                    decision,
                    candidates=[
                        candidate
                        for candidate in decision.candidates
                        if candidate_filter(candidate)
                    ],
                )
                if not decision.candidates:
                    from gateway.upstream import GatewayUpstreamError

                    raise GatewayUpstreamError(
                        403,
                        "Gateway key cannot access any routed account",
                    )
            last_error: Exception | None = None
            for resolved in decision.candidates:
                try:
                    upstream = self._upstream(resolved.backend)
                    response = await upstream.complete(resolved, canonical)
                except Exception as error:
                    attempts.append(_attempt(resolved, error=error))
                    self.request_log.record_attempt(
                        logged["id"],
                        attempt=len(attempts) + 1,
                        model_resolved=resolved.model_id,
                        provider=resolved.provider,
                        account_name=resolved.account_name,
                        error=str(error),
                    )
                    last_error = error
                    if not _retryable(error):
                        raise
                    continue
                response = await self.middleware.after_response(response, context)
                if self.privacy is not None:
                    response = self.privacy.restore_payload(
                        response,
                        scope=privacy_scope,
                    )
                response = _response_from_chat(response, protocol, requested_model)
                attempts.append(_attempt(resolved))
                self._remember_session(decision, resolved, session_key)
                self.request_log.set_routing_trace(
                    logged["id"],
                    _routing_trace(decision, attempts, resolved),
                )
                usage = response.get("usage") or {}
                cached_tokens, reasoning_tokens = _usage_details(usage)
                cost, currency = self._cost_for(resolved.model_id, usage)
                self.request_log.finish(
                    logged["id"],
                    status="ok",
                    model_resolved=resolved.model_id,
                    provider=resolved.provider,
                    account_name=resolved.account_name,
                    http_status=200,
                    duration_ms=int((time.monotonic() - started) * 1000),
                    input_tokens=max(0, int(usage.get("prompt_tokens") or 0) - cached_tokens),
                    output_tokens=int(usage.get("completion_tokens") or 0),
                    cached_tokens=cached_tokens,
                    reasoning_tokens=reasoning_tokens,
                    context_window=resolved.context_window,
                    cost_usd=cost,
                    cost_currency=currency,
                    reasoning_effort=reasoning_effort,
                )
                self._record_session_usage(
                    correlation, resolved, usage, cost, currency
                )
                return response
            if last_error is not None:
                raise last_error
            raise RuntimeError("no routing candidate was available")
        except (PrivacyBlockedError, PrivacyUnavailableError) as error:
            error = _privacy_gateway_error(error)
            self.request_log.set_routing_trace(
                logged["id"],
                _routing_trace(decision, attempts, None, error),
            )
            self.request_log.finish(
                logged["id"],
                status="error",
                duration_ms=int((time.monotonic() - started) * 1000),
                error=str(error),
                billable=0,
            )
            raise error
        except Exception as error:
            self.request_log.set_routing_trace(
                logged["id"],
                _routing_trace(decision, attempts, None, error),
            )
            self.request_log.finish(
                logged["id"],
                status="error",
                duration_ms=int((time.monotonic() - started) * 1000),
                error=str(error),
                billable=0,
            )
            raise

    async def stream(
        self,
        payload: dict[str, Any],
        *,
        client: str | None,
        client_name: str | None = None,
        protocol: str = "openai-chat",
        session_key: str | None = None,
        candidate_filter: Callable[[Any], bool] | None = None,
        correlation: dict[str, str] | None = None,
    ) -> GatewayStream:
        started = time.monotonic()
        requested_model = str(payload.get("model") or "")
        canonical = _request_to_chat(payload, protocol)
        reasoning_effort = _reasoning_effort(payload)
        correlation = correlation or {}
        logged = self.request_log.start(
            model_requested=requested_model,
            stream=True,
            client=client,
            client_name=client_name,
            session_id=correlation.get("session_id"),
            turn_id=correlation.get("turn_id"),
            agent_run_id=correlation.get("agent_run_id"),
            parent_request_id=correlation.get("parent_request_id"),
            attempt=int(correlation.get("attempt") or 1),
        )
        attempts: list[dict[str, Any]] = []
        decision = None
        privacy_scope = session_key or logged["id"]
        try:
            context = _middleware_context(logged, client=client, protocol=protocol)
            canonical = await self.middleware.before_request(canonical, context)
            if self.privacy is not None:
                canonical = self.privacy.mask_payload(
                    canonical,
                    scope=privacy_scope,
                    request_id=logged["id"],
                ).payload
            decision = self.routing.decide(
                requested_model,
                session_key=session_key,
                prompt=_last_user_text(canonical),
                intent=await self._classify_intent(requested_model, canonical),
            )
            if candidate_filter is not None:
                decision = replace(
                    decision,
                    candidates=[
                        candidate
                        for candidate in decision.candidates
                        if candidate_filter(candidate)
                    ],
                )
                if not decision.candidates:
                    from gateway.upstream import GatewayUpstreamError

                    raise GatewayUpstreamError(
                        403,
                        "Gateway key cannot access any routed account",
                    )
            stream = None
            resolved = None
            last_error: Exception | None = None
            for candidate in decision.candidates:
                try:
                    upstream = self._upstream(candidate.backend)
                    stream = await upstream.stream(candidate, canonical)
                except Exception as error:
                    attempts.append(_attempt(candidate, error=error))
                    self.request_log.record_attempt(
                        logged["id"],
                        attempt=len(attempts) + 1,
                        model_resolved=candidate.model_id,
                        provider=candidate.provider,
                        account_name=candidate.account_name,
                        error=str(error),
                    )
                    last_error = error
                    if not _retryable(error):
                        raise
                    continue
                resolved = candidate
                attempts.append(_attempt(candidate))
                break
            if stream is None or resolved is None:
                if last_error is not None:
                    raise last_error
                raise RuntimeError("no routing candidate was available")
            self._remember_session(decision, resolved, session_key)
            self.request_log.set_routing_trace(
                logged["id"],
                _routing_trace(decision, attempts, resolved),
            )
        except (PrivacyBlockedError, PrivacyUnavailableError) as error:
            error = _privacy_gateway_error(error)
            self.request_log.set_routing_trace(
                logged["id"],
                _routing_trace(decision, attempts, None, error),
            )
            self.request_log.finish(
                logged["id"],
                status="error",
                duration_ms=int((time.monotonic() - started) * 1000),
                error=str(error),
                billable=0,
            )
            raise error
        except Exception as error:
            self.request_log.set_routing_trace(
                logged["id"],
                _routing_trace(decision, attempts, None, error),
            )
            self.request_log.finish(
                logged["id"],
                status="error",
                duration_ms=int((time.monotonic() - started) * 1000),
                error=str(error),
                billable=0,
            )
            raise

        usage_tracker = StreamUsageTracker()

        async def upstream_body() -> AsyncIterator[str]:
            status = "ok"
            error_text = None
            first_chunk_at: float | None = None
            try:
                async for chunk in stream.body:
                    if first_chunk_at is None:
                        first_chunk_at = time.monotonic()
                    usage_tracker.feed(chunk)
                    yield chunk
            except Exception as error:
                status = "error"
                error_text = str(error)
                raise
            finally:
                usage_tracker.finish()
                usage = usage_tracker.usage()
                cost, currency = self._cost_for(resolved.model_id, usage)
                self.request_log.finish(
                    logged["id"],
                    status=status,
                    model_resolved=resolved.model_id,
                    provider=resolved.provider,
                    account_name=resolved.account_name,
                    http_status=stream.status_code,
                    duration_ms=int((time.monotonic() - started) * 1000),
                    input_tokens=max(0, usage["prompt_tokens"] - int(usage.get("cached_tokens", 0))),
                    output_tokens=usage["completion_tokens"],
                    cached_tokens=usage.get("cached_tokens", 0),
                    reasoning_tokens=usage.get("reasoning_tokens", 0),
                    context_window=resolved.context_window,
                    cost_usd=cost,
                    cost_currency=currency,
                    error=error_text,
                    ttft_ms=(
                        int((first_chunk_at - started) * 1000)
                        if first_chunk_at is not None
                        else None
                    ),
                    reasoning_effort=reasoning_effort,
                )
                if status == "ok":
                    self._record_session_usage(
                        correlation, resolved, usage, cost, currency
                    )

        body = upstream_body()
        if self.middleware.middleware:
            body = transform_chat_sse(body, self.middleware, context)
        if self.privacy is not None:
            body = self.privacy.restore_sse(body, scope=privacy_scope)
        if protocol != "openai-chat":
            body = convert_chat_sse(
                body,
                protocol=protocol,
                requested_model=requested_model,
            )
        return GatewayStream(status_code=stream.status_code, body=body)

    def list_requests(self, limit: int = 50) -> list[dict[str, Any]]:
        return self.request_log.list(limit=limit)

    def _upstream(self, backend: str) -> Upstream:
        upstream = self.upstreams.get(backend)
        if upstream is None:
            from gateway.upstream import GatewayUpstreamError

            raise GatewayUpstreamError(400, f"unsupported backend: {backend}")
        return upstream

    def _remember_session(self, decision, resolved, session_key: str | None) -> None:
        if not session_key:
            return
        scope = decision.group_name or str(decision.trace["requested_model"])
        self.store.set_session_binding(
            f"{scope}:{session_key}",
            f"{resolved.account_id}:{resolved.model_id}",
        )


def _usage_details(usage: dict[str, Any]) -> tuple[int, int]:
    prompt_details = usage.get("prompt_tokens_details")
    completion_details = usage.get("completion_tokens_details")
    cached = usage.get("cached_tokens") or usage.get("cache_read_input_tokens") or usage.get("cache_read_tokens")
    if isinstance(prompt_details, dict):
        cached = cached or prompt_details.get("cached_tokens")
    reasoning = usage.get("reasoning_tokens") or usage.get("thinking_tokens")
    if isinstance(completion_details, dict):
        reasoning = reasoning or completion_details.get("reasoning_tokens")
    return max(0, int(cached or 0)), max(0, int(reasoning or 0))


def _attempt(resolved, error: Exception | None = None) -> dict[str, Any]:
    attempt = {
        "account_id": resolved.account_id,
        "provider": resolved.provider,
        "account": resolved.account_name,
        "model": resolved.model_id,
        "status": "ok" if error is None else "error",
    }
    if error is not None:
        attempt["error"] = str(error)
        status = getattr(error, "status_code", None)
        if status is not None:
            attempt["status_code"] = status
    return attempt


def _retryable(error: Exception) -> bool:
    status = getattr(error, "status_code", None)
    if status is None:
        return True
    return status in {401, 403, 408, 409, 425, 429} or status >= 500


def _routing_trace(decision, attempts, selected, error=None) -> dict[str, Any]:
    if decision is None:
        return {
            "attempts": attempts,
            "selected_account": None,
            "error": str(error) if error else None,
        }
    trace = dict(decision.trace)
    trace.update(
        {
            "attempts": attempts,
            "selected_account": selected.account_name if selected else None,
            "selected_model": selected.model_id if selected else None,
            "error": str(error) if error else None,
        }
    )
    return trace


def _request_to_chat(payload: dict[str, Any], protocol: str) -> dict[str, Any]:
    if protocol == "openai-chat":
        return payload
    if protocol == "openai-responses":
        return responses_request_to_chat(payload)
    if protocol == "anthropic-messages":
        return anthropic_request_to_chat(payload)
    if protocol == "gemini":
        return gemini_request_to_chat(payload, str(payload["model"]))
    raise ValueError(f"unsupported inbound protocol: {protocol}")


def _middleware_context(
    logged: dict[str, Any],
    *,
    client: str | None,
    protocol: str,
) -> dict[str, Any]:
    return {
        "request_id": logged["id"],
        "client": client,
        "protocol": protocol,
    }


def _reasoning_effort(payload: dict[str, Any]) -> str | None:
    value = payload.get("reasoning_effort")
    if value is None:
        reasoning = payload.get("reasoning")
        if isinstance(reasoning, dict):
            value = reasoning.get("effort")
        elif isinstance(reasoning, str):
            value = reasoning
    text = str(value).strip() if value is not None else ""
    return text or None


def _privacy_gateway_error(error: Exception):
    from gateway.upstream import GatewayUpstreamError

    status = int(getattr(error, "status_code", 503))
    return GatewayUpstreamError(status, str(error))


def _response_from_chat(
    response: dict[str, Any],
    protocol: str,
    requested_model: str,
) -> dict[str, Any]:
    if protocol == "openai-chat":
        return response
    if protocol == "openai-responses":
        return chat_response_to_responses(response, requested_model)
    if protocol == "anthropic-messages":
        return chat_response_to_anthropic(response, requested_model)
    if protocol == "gemini":
        return chat_response_to_gemini(response, requested_model)
    raise ValueError(f"unsupported inbound protocol: {protocol}")


def _last_user_text(payload: dict[str, Any]) -> str | None:
    """Return the last user message text for intent routing."""
    messages = payload.get("messages")
    if not isinstance(messages, list):
        return None
    for message in reversed(messages):
        if not isinstance(message, dict) or message.get("role") != "user":
            continue
        content = message.get("content")
        if isinstance(content, str):
            return content
        if isinstance(content, list):
            parts = [
                str(part.get("text"))
                for part in content
                if isinstance(part, dict) and isinstance(part.get("text"), str)
            ]
            if parts:
                return " ".join(parts)
    return None
