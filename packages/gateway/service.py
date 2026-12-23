"""Gateway request orchestration, routing, and usage logging."""

from __future__ import annotations

import asyncio
import json
import time
from collections.abc import AsyncIterator, Callable
from dataclasses import replace
from typing import Any, Protocol

import httpx
from agent_runtime.sessions import SessionStore
from core.pricing import estimate_cost
from model_platform.control_plane import ControlPlaneStore
from privacy.engine import (
    PrivacyBlockedError,
    PrivacyEngine,
    PrivacyUnavailableError,
)

from gateway.errors import (
    GatewayError,
    classify_failure,
    is_retryable,
    scrub_error_text,
)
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
from gateway.middleware import (
    GatewayMiddlewarePipeline,
    transform_chat_sse,
)
from gateway.request_log import GatewayRequestLog
from gateway.routing import RoutingEngine, RoutingError
from gateway.streaming import convert_chat_sse
from gateway.upstream import (
    AnthropicUpstream,
    GatewayStream,
    GatewayUpstreamError,
    GeminiUpstream,
    MockUpstream,
    OpenAICompatibleUpstream,
    OpenAIResponsesUpstream,
)
from gateway.usage import StreamUsageTracker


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
        guardrail=None,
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
        self.guardrail = guardrail
        from model_platform.app_settings import AppSettingsStore

        self.settings = AppSettingsStore(store)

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
        except Exception:  # noqa: BLE001, S110 - accounting must not break responses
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
                    "purpose": model.get("purpose", "embedding" if model["protocol"] == "openai-embedding" else "chat"),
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

    # ---- failure / health helpers ---------------------------------------
    def _fail(self, error: BaseException, attempts: list[dict[str, Any]]) -> GatewayError:
        failure_class = classify_failure(error)
        if failure_class == "all_candidates_failed":
            detail = "all upstream candidates failed"
            status = 504 if getattr(error, "status_code", None) == 504 else 502
            if last_class(attempts) == "upstream_timeout":
                status = 504
            return GatewayError(
                "all_candidates_failed", detail, status_code=status, attempts=attempts
            )
        return GatewayError(
            failure_class,
            str(error) or failure_class,
            status_code=getattr(error, "status_code", None),
            attempts=attempts,
        )

    def _health_check(self):
        def check(model: Any) -> bool:
            health = self.request_log.get_candidate_health(
                model.account_id, model.model_id
            )
            return not health.get("in_cooldown")

        return check

    def _record_candidate_failure(self, resolved: Any, settings: dict[str, Any]) -> None:
        self.request_log.record_candidate_failure(
            resolved.account_id,
            resolved.model_id,
            threshold=int(settings.get("gateway_candidate_failure_threshold") or 3),
            cooldown_seconds=int(settings.get("gateway_candidate_cooldown_seconds") or 60),
        )

    def _record_candidate_success(self, resolved: Any) -> None:
        self.request_log.record_candidate_success(resolved.account_id, resolved.model_id)

    def _guardrail_tenant(self, ctx: dict[str, Any]) -> str | None:
        return ctx.get("tenant_id") or ctx.get("guardrail_tenant_id")

    @staticmethod
    def _guardrail_extra(result: dict[str, Any], stage: str) -> dict[str, Any]:
        hits = result.get("hits") or []
        blocks = [hit for hit in hits if hit.get("action") == "block"]
        first = blocks[0] if blocks else (hits[0] if hits else {})
        info: dict[str, Any] = {
            "stage": stage,
            "policy_id": first.get("policy_id"),
            "rule_id": first.get("rule_id"),
            "category": first.get("category"),
            "action": "block",
        }
        if result.get("reason"):
            info["reason"] = result["reason"]
        return {"guardrail": info}

    async def _guardrail_request_eval(
        self, payload: dict[str, Any], ctx: dict[str, Any], model: str | None,
    ) -> tuple[dict[str, Any], list[dict[str, Any]]]:
        if self.guardrail is None:
            return payload, []
        tenant_id = self._guardrail_tenant(ctx)
        if not tenant_id:
            return payload, []
        result = await self.guardrail.evaluate_request(
            tenant_id, payload, model=model, request_id=str(ctx.get("request_id") or ""),
            key_id=ctx.get("key_id"),
        )
        if not result.get("enabled"):
            return payload, []
        if result.get("decision") == "block":
            raise GatewayError(
                "guardrail_blocked", "request blocked by guardrail", status_code=451,
                extra=self._guardrail_extra(result, "request"),
            )
        if result.get("decision") == "unavailable":
            raise GatewayError(
                "guardrail_unavailable", "guardrail unavailable", status_code=503,
                extra=self._guardrail_extra(result, "request"),
            )
        warnings = [
            {"code": "guardrail_warning", **warning} for warning in (result.get("warnings") or [])
        ]
        return result.get("payload") or payload, warnings

    async def _guardrail_response_eval(
        self, payload: dict[str, Any], ctx: dict[str, Any], model: str | None,
    ) -> tuple[dict[str, Any], list[dict[str, Any]]]:
        if self.guardrail is None:
            return payload, []
        tenant_id = self._guardrail_tenant(ctx)
        if not tenant_id:
            return payload, []
        result = await self.guardrail.evaluate_response(
            tenant_id, payload, model=model, request_id=str(ctx.get("request_id") or ""),
            key_id=ctx.get("key_id"),
        )
        if not result.get("enabled"):
            return payload, []
        if result.get("decision") == "block":
            raise GatewayError(
                "guardrail_blocked", "response blocked by guardrail", status_code=451,
                extra=self._guardrail_extra(result, "response"),
            )
        if result.get("decision") == "unavailable":
            raise GatewayError(
                "guardrail_unavailable", "guardrail unavailable", status_code=503,
                extra=self._guardrail_extra(result, "response"),
            )
        warnings = [
            {"code": "guardrail_warning", **warning} for warning in (result.get("warnings") or [])
        ]
        return result.get("payload") or payload, warnings

    def _decide(
        self,
        requested_model: str,
        canonical: dict[str, Any],
        *,
        session_key: str | None,
        intent: str | None,
        reasoning_effort: str | None,
        candidate_filter: Callable[[Any], bool] | None,
        purpose: str = "chat",
    ):
        requirements = _requirements(canonical, reasoning_effort)
        try:
            decision = self.routing.decide(
                requested_model,
                session_key=session_key,
                prompt=_last_user_text(canonical),
                intent=intent,
                requirements=requirements,
                health_check=self._health_check(),
                purpose=purpose,
            )
        except RoutingError as error:
            excluded = list(getattr(error, "excluded", []) or [])
            message = str(error)
            status = getattr(error, "status_code", None) or (
                404 if (
                    "no enabled account" in message or "group not found" in message
                ) else 400
            )
            raise _NoCandidate(
                message, excluded, status_code=status,
                failure_class=getattr(error, "failure_class", None),
            ) from error
        if candidate_filter is not None:
            kept = []
            extra = []
            for candidate in decision.candidates:
                filtered = candidate_filter(candidate)
                if isinstance(filtered, str):
                    allowed, reason = False, filtered
                else:
                    allowed, reason = bool(filtered), "account_not_allowed"
                if allowed:
                    kept.append(candidate)
                else:
                    extra.append(
                        {
                            "account_id": candidate.account_id,
                            "provider": candidate.provider,
                            "account": candidate.account_name,
                            "model": candidate.model_id,
                            "reason": reason,
                        }
                    )
            trace = dict(decision.trace)
            trace["excluded"] = list(trace.get("excluded", [])) + extra
            decision = replace(decision, candidates=kept, trace=trace)
            if not kept:
                reasons = {item["reason"] for item in extra}
                if extra and reasons == {"model_not_entitled"}:
                    raise _NoCandidate(
                        "model is not allowed by tenant plan",
                        trace["excluded"],
                        status_code=403,
                        failure_class="model_not_entitled",
                    )
                raise _NoCandidate(
                    "Gateway key cannot access any routed account",
                    trace["excluded"],
                    status_code=403,
                )
        return decision

    def _warnings_for(self, resolved: Any, reasoning_effort: str | None) -> list[dict[str, Any]]:
        if reasoning_effort and not getattr(resolved, "supports_thinking", False):
            return [
                {
                    "code": "reasoning_suppressed",
                    "detail": (
                        f"model {resolved.model_id} does not support reasoning effort; "
                        f"requested {reasoning_effort}"
                    ),
                }
            ]
        return []

    def _finalize_error(
        self,
        logged: dict[str, Any],
        started: float,
        error: GatewayError,
        decision: Any,
        attempts: list[dict[str, Any]],
        excluded: list[dict[str, Any]],
        settings: dict[str, Any],
        *,
        stream: bool,
        http_status: int | None = None,
    ) -> None:
        self.request_log.set_routing_trace(
            logged["id"],
            _routing_trace(decision, attempts, None, error, excluded),
        )
        self.request_log.finish(
            logged["id"],
            status="error",
            duration_ms=int((time.monotonic() - started) * 1000),
            error=error.detail,
            billable=0,
            http_status=http_status or error.status_code,
            failure_class=error.failure_class,
            warnings=None,
            excluded=excluded or None,
        )

    # ---- operations -----------------------------------------------------
    async def embed(
        self,
        payload: dict[str, Any],
        *,
        client: str | None,
        client_name: str | None = None,
        session_key: str | None = None,
        candidate_filter: Callable[[Any], bool] | None = None,
        correlation: dict[str, str] | None = None,
        request_id: str | None = None,
        request_context: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        from gateway.embeddings import (
            EmbeddingResponseError,
            input_texts,
            normalize_embedding_response,
            validate_embedding_payload,
        )

        validated = validate_embedding_payload(payload, self.store.get_embedding_config())
        requested_model = validated["model"]
        correlation = correlation or {}
        ctx = request_context if request_context is not None else {}
        started = time.monotonic()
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
            request_id=request_id,
            protocol="openai-embeddings",
            tenant_id=ctx.get("tenant_id"),
            key_id=ctx.get("key_id"),
        )
        ctx["request_id"] = logged["id"]
        attempts: list[dict[str, Any]] = []
        excluded: list[dict[str, Any]] = []
        decision = None
        settings = self.settings.get()
        max_attempts = int(settings.get("gateway_max_failover_attempts") or 3)
        guardrail_warnings: list[dict[str, Any]] = []
        try:
            paying_payload, guardrail_warnings = await self._guardrail_request_eval(
                validated, ctx, requested_model
            )
            if guardrail_warnings:
                ctx["warnings"] = guardrail_warnings
            try:
                decision = self._decide(
                    requested_model,
                    {},
                    session_key=session_key,
                    intent=None,
                    reasoning_effort=None,
                    candidate_filter=candidate_filter,
                    purpose="embedding",
                )
            except _NoCandidate as error:
                excluded = error.excluded
                raise GatewayError(
                    error.failure_class or "no_eligible_candidate",
                    str(error),
                    status_code=error.status_code,
                    attempts=None,
                ) from error
            excluded = list(decision.trace.get("excluded", []))
            last_error: Exception | None = None
            for resolved in decision.candidates[:max_attempts]:
                if not ctx.get("_upstream_attempt_notified") and callable(ctx.get("on_upstream_attempt")):
                    ctx["_upstream_attempt_notified"] = True
                    ctx["on_upstream_attempt"]()
                attempt_started = time.monotonic()
                try:
                    upstream = self._embedding_upstream(resolved.backend)
                    raw_response = await upstream.embed(
                        resolved, {**paying_payload, "model": resolved.model_id}
                    )
                    response, usage, estimated = normalize_embedding_response(
                        raw_response,
                        requested_model=requested_model,
                        input_count=len(input_texts(paying_payload["input"])),
                        encoding_format=validated["encoding_format"],
                        input_texts=input_texts(paying_payload["input"]),
                    )
                except EmbeddingResponseError as error:
                    error = GatewayUpstreamError(
                        502, str(error), failure_class="upstream_malformed"
                    )
                    duration_ms = int((time.monotonic() - attempt_started) * 1000)
                    attempts.append(_attempt(resolved, error=error, failure_class="upstream_malformed", duration_ms=duration_ms))
                    self.request_log.record_attempt(
                        logged["id"], attempt=len(attempts) + 1,
                        model_resolved=resolved.model_id, provider=resolved.provider,
                        account_name=resolved.account_name,
                        error=scrub_error_text(str(error)), duration_ms=duration_ms,
                        failure_class="upstream_malformed",
                    )
                    last_error = error
                    self._record_candidate_failure(resolved, settings)
                    continue
                except Exception as error:
                    duration_ms = int((time.monotonic() - attempt_started) * 1000)
                    failure_class = classify_failure(error)
                    attempts.append(_attempt(resolved, error=error, failure_class=failure_class, duration_ms=duration_ms))
                    self.request_log.record_attempt(
                        logged["id"], attempt=len(attempts) + 1,
                        model_resolved=resolved.model_id, provider=resolved.provider,
                        account_name=resolved.account_name,
                        error=scrub_error_text(str(error)), duration_ms=duration_ms,
                        failure_class=failure_class,
                    )
                    last_error = error
                    if not _known_upstream_error(error):
                        raise
                    if is_retryable(error):
                        self._record_candidate_failure(resolved, settings)
                        continue
                    raise GatewayError(
                        failure_class, str(error),
                        status_code=getattr(error, "status_code", None), attempts=attempts,
                    ) from error
                attempts.append(_attempt(resolved, duration_ms=int((time.monotonic() - attempt_started) * 1000)))
                self._record_candidate_success(resolved)
                warnings = list(guardrail_warnings)
                ctx["warnings"] = warnings
                self.request_log.set_routing_trace(
                    logged["id"],
                    _routing_trace(decision, attempts, resolved, excluded=excluded),
                )
                self.request_log.set_routing_context(
                    logged["id"], warnings=warnings or None, excluded=excluded or None
                )
                cost, currency = self._cost_for(requested_model, usage)
                self.request_log.finish(
                    logged["id"],
                    status="ok",
                    model_resolved=resolved.model_id,
                    provider=resolved.provider,
                    account_name=resolved.account_name,
                    http_status=200,
                    duration_ms=int((time.monotonic() - started) * 1000),
                    input_tokens=int(usage.get("prompt_tokens") or 0),
                    output_tokens=0,
                    cached_tokens=0,
                    reasoning_tokens=0,
                    context_window=resolved.context_window,
                    cost_usd=cost,
                    cost_currency=currency,
                    warnings=warnings or None,
                    excluded=excluded or None,
                    usage_estimated=estimated,
                )
                self._record_session_usage(correlation, resolved, usage, cost, currency)
                if ctx.get("billing"):
                    from billing_platform.service import settle_billing_context

                    settle_billing_context(ctx, usage, cost_usd=cost)
                return response
            if last_error is not None:
                last_failure = classify_failure(last_error)
                if last_failure == "upstream_malformed":
                    raise GatewayError(
                        "upstream_malformed",
                        scrub_error_text(str(last_error)),
                        status_code=502,
                        attempts=attempts,
                    ) from last_error
                raise GatewayError(
                    "all_candidates_failed",
                    "all upstream candidates failed",
                    status_code=(504 if last_failure == "upstream_timeout" else 502),
                    attempts=attempts,
                ) from last_error
            raise GatewayError(
                "no_eligible_candidate", "no routing candidate was available", attempts=attempts
            )
        except asyncio.CancelledError:
            error = GatewayError("client_cancelled", "client cancelled request")
            error.request_id = logged["id"]
            ctx["failure_class"] = "client_cancelled"
            self._finalize_error(logged, started, error, decision, attempts, excluded, settings, stream=False)
            if ctx.get("billing"):
                from billing_platform.service import release_billing_context

                release_billing_context(ctx)
            raise
        except GatewayError as error:
            error.request_id = error.request_id or logged["id"]
            ctx["failure_class"] = error.failure_class
            self._finalize_error(logged, started, error, decision, attempts, excluded, settings, stream=False)
            if ctx.get("billing"):
                from billing_platform.service import release_billing_context

                release_billing_context(ctx)
            raise
        except Exception as error:
            if not _known_upstream_error(error):
                internal = GatewayError("all_candidates_failed", str(error), status_code=500)
                internal.request_id = logged["id"]
                ctx["failure_class"] = internal.failure_class
                self._finalize_error(logged, started, internal, decision, attempts, excluded, settings, stream=False)
                if ctx.get("billing"):
                    from billing_platform.service import release_billing_context

                    release_billing_context(ctx)
                raise
            gateway_error = self._fail(error, attempts)
            gateway_error.request_id = logged["id"]
            ctx["failure_class"] = gateway_error.failure_class
            self._finalize_error(logged, started, gateway_error, decision, attempts, excluded, settings, stream=False)
            if ctx.get("billing"):
                from billing_platform.service import release_billing_context

                release_billing_context(ctx)
            raise gateway_error from error

    def _embedding_upstream(self, backend: str):
        upstream = self._upstream(backend)
        if not callable(getattr(upstream, "embed", None)):
            raise GatewayUpstreamError(400, "backend does not support embeddings", failure_class="invalid_request")
        return upstream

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
        request_id: str | None = None,
        request_context: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        started = time.monotonic()
        requested_model = str(payload.get("model") or "")
        canonical = _request_to_chat(payload, protocol)
        reasoning_effort = _reasoning_effort(payload)
        correlation = correlation or {}
        ctx = request_context if request_context is not None else {}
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
            request_id=request_id,
            protocol=protocol,
        )
        ctx["request_id"] = logged["id"]
        attempts: list[dict[str, Any]] = []
        excluded: list[dict[str, Any]] = []
        decision = None
        privacy_scope = session_key or logged["id"]
        settings = self.settings.get()
        max_attempts = int(settings.get("gateway_max_failover_attempts") or 3)
        guardrail_warnings: list[dict[str, Any]] = []
        try:
            context = _middleware_context(logged, client=client, protocol=protocol)
            canonical = await self.middleware.before_request(canonical, context)
            canonical, guardrail_warnings = await self._guardrail_request_eval(canonical, ctx, requested_model)
            if self.privacy is not None:
                canonical = self.privacy.mask_payload(
                    canonical,
                    scope=privacy_scope,
                    request_id=logged["id"],
                ).payload
            try:
                decision = self._decide(
                    requested_model,
                    canonical,
                    session_key=session_key,
                    intent=await self._classify_intent(requested_model, canonical),
                    reasoning_effort=reasoning_effort,
                    candidate_filter=candidate_filter,
                )
            except _NoCandidate as error:
                excluded = error.excluded
                raise GatewayError(
                    error.failure_class or "no_eligible_candidate",
                    str(error),
                    status_code=error.status_code,
                    attempts=None,
                ) from error
            excluded = list(decision.trace.get("excluded", []))
            last_error: Exception | None = None
            for resolved in decision.candidates[:max_attempts]:
                if not ctx.get("_upstream_attempt_notified") and callable(ctx.get("on_upstream_attempt")):
                    ctx["_upstream_attempt_notified"] = True
                    ctx["on_upstream_attempt"]()
                attempt_started = time.monotonic()
                try:
                    upstream = self._upstream(resolved.backend)
                    response = await upstream.complete(resolved, canonical)
                except Exception as error:
                    duration_ms = int((time.monotonic() - attempt_started) * 1000)
                    failure_class = classify_failure(error)
                    attempts.append(
                        _attempt(
                            resolved,
                            error=error,
                            failure_class=failure_class,
                            duration_ms=duration_ms,
                        )
                    )
                    self.request_log.record_attempt(
                        logged["id"],
                        attempt=len(attempts) + 1,
                        model_resolved=resolved.model_id,
                        provider=resolved.provider,
                        account_name=resolved.account_name,
                        error=scrub_error_text(str(error)),
                        duration_ms=duration_ms,
                        failure_class=failure_class,
                    )
                    last_error = error
                    if not _known_upstream_error(error):
                        raise
                    if is_retryable(error):
                        self._record_candidate_failure(resolved, settings)
                        continue
                    raise GatewayError(
                        failure_class,
                        str(error),
                        status_code=getattr(error, "status_code", None),
                        attempts=attempts,
                    ) from error
                response = await self.middleware.after_response(response, context)
                if self.privacy is not None:
                    response = self.privacy.restore_payload(
                        response,
                        scope=privacy_scope,
                    )
                response, response_guardrail_warnings = await self._guardrail_response_eval(
                    response, ctx, requested_model
                )
                response = _response_from_chat(response, protocol, requested_model)
                attempts.append(
                    _attempt(
                        resolved,
                        duration_ms=int((time.monotonic() - attempt_started) * 1000),
                    )
                )
                self._remember_session(decision, resolved, session_key)
                warnings = (
                    self._warnings_for(resolved, reasoning_effort)
                    + guardrail_warnings + response_guardrail_warnings
                )
                ctx["warnings"] = warnings
                self.request_log.set_routing_trace(
                    logged["id"],
                    _routing_trace(decision, attempts, resolved, excluded=excluded),
                )
                self.request_log.set_routing_context(
                    logged["id"], warnings=warnings or None, excluded=excluded or None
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
                    warnings=warnings or None,
                    excluded=excluded or None,
                )
                self._record_candidate_success(resolved)
                self._record_session_usage(correlation, resolved, usage, cost, currency)
                if ctx.get("billing"):
                    from billing_platform.service import settle_billing_context

                    settle_billing_context(ctx, usage, cost_usd=cost)
                return response
            if last_error is not None:
                raise GatewayError(
                    "all_candidates_failed",
                    "all upstream candidates failed",
                    status_code=(
                        504 if classify_failure(last_error) == "upstream_timeout" else 502
                    ),
                    attempts=attempts,
                ) from last_error
            raise GatewayError(
                "no_eligible_candidate", "no routing candidate was available", attempts=attempts
            )
        except (PrivacyBlockedError, PrivacyUnavailableError) as error:
            mapped = _privacy_gateway_error(error)
            gateway_error = GatewayError(
                classify_failure(mapped),
                str(mapped),
                status_code=getattr(mapped, "status_code", 503),
                attempts=attempts or None,
            )
            gateway_error.request_id = logged["id"]
            ctx["failure_class"] = gateway_error.failure_class
            self._finalize_error(logged, started, gateway_error, decision, attempts, excluded, settings, stream=False)
            if ctx.get("billing"):
                from billing_platform.service import release_billing_context

                release_billing_context(ctx)
            raise gateway_error from error
        except asyncio.CancelledError:
            error = GatewayError("client_cancelled", "client cancelled request")
            error.request_id = logged["id"]
            ctx["failure_class"] = "client_cancelled"
            self._finalize_error(logged, started, error, decision, attempts, excluded, settings, stream=False)
            if ctx.get("billing"):
                from billing_platform.service import release_billing_context

                release_billing_context(ctx)
            raise
        except GatewayError as error:
            error.request_id = error.request_id or logged["id"]
            ctx["failure_class"] = error.failure_class
            self._finalize_error(logged, started, error, decision, attempts, excluded, settings, stream=False)
            if ctx.get("billing"):
                from billing_platform.service import release_billing_context

                release_billing_context(ctx)
            raise
        except Exception as error:
            if not _known_upstream_error(error):
                internal = GatewayError(
                    "all_candidates_failed", str(error), status_code=500
                )
                internal.request_id = logged["id"]
                ctx["failure_class"] = internal.failure_class
                self._finalize_error(
                    logged, started, internal, decision, attempts, excluded, settings, stream=False
                )
                if ctx.get("billing"):
                    from billing_platform.service import release_billing_context

                    release_billing_context(ctx)
                raise
            gateway_error = self._fail(error, attempts)
            gateway_error.request_id = logged["id"]
            ctx["failure_class"] = gateway_error.failure_class
            self._finalize_error(logged, started, gateway_error, decision, attempts, excluded, settings, stream=False)
            if ctx.get("billing"):
                from billing_platform.service import release_billing_context

                release_billing_context(ctx)
            raise gateway_error from error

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
        request_id: str | None = None,
        request_context: dict[str, Any] | None = None,
    ) -> GatewayStream:
        started = time.monotonic()
        requested_model = str(payload.get("model") or "")
        canonical = _request_to_chat(payload, protocol)
        reasoning_effort = _reasoning_effort(payload)
        correlation = correlation or {}
        ctx = request_context if request_context is not None else {}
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
            request_id=request_id,
            protocol=protocol,
        )
        ctx["request_id"] = logged["id"]
        attempts: list[dict[str, Any]] = []
        excluded: list[dict[str, Any]] = []
        decision = None
        privacy_scope = session_key or logged["id"]
        settings = self.settings.get()
        max_attempts = int(settings.get("gateway_max_failover_attempts") or 3)
        guardrail_warnings: list[dict[str, Any]] = []
        try:
            context = _middleware_context(logged, client=client, protocol=protocol)
            canonical = await self.middleware.before_request(canonical, context)
            canonical, guardrail_warnings = await self._guardrail_request_eval(canonical, ctx, requested_model)
            if self.privacy is not None:
                canonical = self.privacy.mask_payload(
                    canonical,
                    scope=privacy_scope,
                    request_id=logged["id"],
                ).payload
            try:
                decision = self._decide(
                    requested_model,
                    canonical,
                    session_key=session_key,
                    intent=await self._classify_intent(requested_model, canonical),
                    reasoning_effort=reasoning_effort,
                    candidate_filter=candidate_filter,
                )
            except _NoCandidate as error:
                excluded = error.excluded
                raise GatewayError(
                    error.failure_class or "no_eligible_candidate", str(error),
                    status_code=error.status_code,
                ) from error
            excluded = list(decision.trace.get("excluded", []))
            stream = None
            resolved = None
            first_chunk: str | None = None
            iterator = None
            last_error: Exception | None = None
            for candidate in decision.candidates[:max_attempts]:
                if not ctx.get("_upstream_attempt_notified") and callable(ctx.get("on_upstream_attempt")):
                    ctx["_upstream_attempt_notified"] = True
                    ctx["on_upstream_attempt"]()
                attempt_started = time.monotonic()
                try:
                    upstream = self._upstream(candidate.backend)
                    raw_stream = await upstream.stream(candidate, canonical)
                    candidate_iterator = raw_stream.body.__aiter__()
                    try:
                        first_chunk = await candidate_iterator.__anext__()
                    except StopAsyncIteration:
                        first_chunk = None
                    if first_chunk is None:
                        from gateway.upstream import GatewayUpstreamError

                        raise GatewayUpstreamError(
                            502,
                            "upstream stream ended without events",
                            failure_class="upstream_malformed",
                        )
                except Exception as error:
                    duration_ms = int((time.monotonic() - attempt_started) * 1000)
                    failure_class = classify_failure(error)
                    attempts.append(
                        _attempt(
                            candidate,
                            error=error,
                            failure_class=failure_class,
                            duration_ms=duration_ms,
                        )
                    )
                    self.request_log.record_attempt(
                        logged["id"],
                        attempt=len(attempts) + 1,
                        model_resolved=candidate.model_id,
                        provider=candidate.provider,
                        account_name=candidate.account_name,
                        error=scrub_error_text(str(error)),
                        duration_ms=duration_ms,
                        failure_class=failure_class,
                    )
                    last_error = error
                    if not _known_upstream_error(error):
                        raise
                    if is_retryable(error):
                        self._record_candidate_failure(candidate, settings)
                        continue
                    raise GatewayError(
                        failure_class,
                        str(error),
                        status_code=getattr(error, "status_code", None),
                        attempts=attempts,
                    ) from error
                resolved = candidate
                stream = raw_stream
                iterator = candidate_iterator
                attempts.append(
                    _attempt(
                        candidate,
                        duration_ms=int((time.monotonic() - attempt_started) * 1000),
                    )
                )
                break
            if stream is None or resolved is None or iterator is None:
                if last_error is not None:
                    raise GatewayError(
                        "all_candidates_failed",
                        "all upstream candidates failed",
                        status_code=(
                            504 if classify_failure(last_error) == "upstream_timeout" else 502
                        ),
                        attempts=attempts,
                    ) from last_error
                raise GatewayError(
                    "no_eligible_candidate", "no routing candidate was available", attempts=attempts
                )
            self._remember_session(decision, resolved, session_key)
            warnings = self._warnings_for(resolved, reasoning_effort) + guardrail_warnings
            ctx["warnings"] = warnings
            self.request_log.set_routing_trace(
                logged["id"],
                _routing_trace(decision, attempts, resolved, excluded=excluded),
            )
            self.request_log.set_routing_context(
                logged["id"], warnings=warnings or None, excluded=excluded or None
            )
        except (PrivacyBlockedError, PrivacyUnavailableError) as error:
            mapped = _privacy_gateway_error(error)
            gateway_error = GatewayError(
                classify_failure(mapped),
                str(mapped),
                status_code=getattr(mapped, "status_code", 503),
                attempts=attempts or None,
            )
            gateway_error.request_id = logged["id"]
            ctx["failure_class"] = gateway_error.failure_class
            self._finalize_error(logged, started, gateway_error, decision, attempts, excluded, settings, stream=True)
            if ctx.get("billing"):
                from billing_platform.service import release_billing_context

                release_billing_context(ctx)
            raise gateway_error from error
        except asyncio.CancelledError:
            error = GatewayError("client_cancelled", "client cancelled request")
            error.request_id = logged["id"]
            ctx["failure_class"] = "client_cancelled"
            self._finalize_error(logged, started, error, decision, attempts, excluded, settings, stream=True)
            if ctx.get("billing"):
                from billing_platform.service import release_billing_context

                release_billing_context(ctx)
            raise
        except GatewayError as error:
            error.request_id = error.request_id or logged["id"]
            ctx["failure_class"] = error.failure_class
            self._finalize_error(logged, started, error, decision, attempts, excluded, settings, stream=True)
            if ctx.get("billing"):
                from billing_platform.service import release_billing_context

                release_billing_context(ctx)
            raise
        except Exception as error:
            if not _known_upstream_error(error):
                internal = GatewayError(
                    "all_candidates_failed", str(error), status_code=500
                )
                internal.request_id = logged["id"]
                ctx["failure_class"] = internal.failure_class
                self._finalize_error(
                    logged, started, internal, decision, attempts, excluded, settings, stream=True
                )
                if ctx.get("billing"):
                    from billing_platform.service import release_billing_context

                    release_billing_context(ctx)
                raise
            gateway_error = self._fail(error, attempts)
            gateway_error.request_id = logged["id"]
            ctx["failure_class"] = gateway_error.failure_class
            self._finalize_error(logged, started, gateway_error, decision, attempts, excluded, settings, stream=True)
            if ctx.get("billing"):
                from billing_platform.service import release_billing_context

                release_billing_context(ctx)
            raise gateway_error from error

        usage_tracker = StreamUsageTracker()
        final_warnings = warnings
        final_excluded = excluded

        async def upstream_body() -> AsyncIterator[str]:
            status = "ok"
            error_text = None
            failure_class: str | None = None
            first_chunk_at: float | None = None
            try:
                if first_chunk is not None:
                    first_chunk_at = time.monotonic()
                    usage_tracker.feed(first_chunk)
                    yield first_chunk
                async for chunk in iterator:
                    if first_chunk_at is None:
                        first_chunk_at = time.monotonic()
                    usage_tracker.feed(chunk)
                    yield chunk
            except (asyncio.CancelledError, GeneratorExit):
                status = "cancelled"
                failure_class = "client_cancelled"
                raise
            except Exception as error:
                status = "error"
                failure_class = classify_failure(error)
                error_text = scrub_error_text(str(error))
                raise
            finally:
                def _finalize_stream_body() -> None:
                    usage_tracker.finish()
                    current_usage = usage_tracker.usage()
                    current_cost, current_currency = self._cost_for(resolved.model_id, current_usage)
                    state = ctx.get("guardrail_stream")
                    blocked = bool(state is not None and (getattr(state, "blocked", False) or getattr(state, "unavailable", False)))
                    final_status = status
                    final_failure = failure_class
                    final_error = error_text
                    billing_usage = current_usage
                    billing_cost = current_cost
                    billing_currency = current_currency
                    if blocked:
                        final_status = "error"
                        final_failure = "guardrail_unavailable" if state.unavailable else "guardrail_blocked"
                        final_error = "guardrail unavailable" if state.unavailable else "response blocked by guardrail"
                        delivered_chars = int(getattr(state, "delivered_output_chars", 0) or 0)
                        if delivered_chars > 0:
                            estimated = max(1, (delivered_chars + 3) // 4)
                            billing_usage = {"prompt_tokens": 0, "completion_tokens": estimated, "total_tokens": estimated}
                            billing_cost, billing_currency = self._cost_for(resolved.model_id, billing_usage)
                        else:
                            billing_usage = {"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0}
                            billing_cost, billing_currency = 0.0, current_currency
                    if final_status == "error" and final_failure in {
                        "upstream_timeout",
                        "upstream_malformed",
                        "all_candidates_failed",
                    }:
                        self._record_candidate_failure(resolved, settings)
                    self.request_log.finish(
                        logged["id"],
                        status=final_status,
                        model_resolved=resolved.model_id,
                        provider=resolved.provider,
                        account_name=resolved.account_name,
                        http_status=stream.status_code,
                        duration_ms=int((time.monotonic() - started) * 1000),
                        input_tokens=max(0, int(billing_usage.get("prompt_tokens") or 0) - int(billing_usage.get("cached_tokens", 0))),
                        output_tokens=int(billing_usage.get("completion_tokens") or 0),
                        cached_tokens=billing_usage.get("cached_tokens", 0),
                        reasoning_tokens=billing_usage.get("reasoning_tokens", 0),
                        context_window=resolved.context_window,
                        cost_usd=billing_cost,
                        cost_currency=billing_currency,
                        error=final_error,
                        billable=1 if final_status == "ok" else 0,
                        ttft_ms=(
                            int((first_chunk_at - started) * 1000)
                            if first_chunk_at is not None
                            else None
                        ),
                        reasoning_effort=reasoning_effort,
                        failure_class=final_failure,
                        warnings=final_warnings or None,
                        excluded=final_excluded or None,
                    )
                    if blocked:
                        from billing_platform.service import (
                            release_billing_context,
                            settle_billing_context,
                        )

                        if int(billing_usage.get("completion_tokens") or 0) > 0:
                            settle_billing_context(ctx, billing_usage, cost_usd=billing_cost)
                        else:
                            release_billing_context(ctx)
                    elif final_status == "ok":
                        self._record_candidate_success(resolved)
                        self._record_session_usage(
                            correlation, resolved, current_usage, current_cost, current_currency
                        )
                        if ctx.get("billing"):
                            from billing_platform.service import settle_billing_context

                            settle_billing_context(ctx, current_usage, cost_usd=current_cost)
                    elif ctx.get("billing"):
                        from billing_platform.service import (
                            release_billing_context,
                            settle_billing_context,
                        )

                        partial = int(current_usage.get("prompt_tokens") or 0) + int(current_usage.get("completion_tokens") or 0)
                        if final_status == "cancelled" and partial > 0:
                            settle_billing_context(ctx, current_usage, cost_usd=current_cost)
                        else:
                            release_billing_context(ctx)
                if ctx.get("guardrail_stream") is not None:
                    ctx["_stream_finalizer"] = _finalize_stream_body
                else:
                    _finalize_stream_body()

        body = upstream_body()
        if self.middleware.middleware:
            body = transform_chat_sse(body, self.middleware, context)
        if self.privacy is not None:
            body = self.privacy.restore_sse(body, scope=privacy_scope)
        if self.guardrail is not None:
            tenant_id = self._guardrail_tenant(ctx)
            if tenant_id:
                snapshot = self.guardrail.stream_snapshot(tenant_id, model=requested_model)
                if snapshot is not None:
                    from guardrail_platform.streaming import (
                        GuardrailStreamState,
                        guardrail_stream,
                    )

                    state = GuardrailStreamState()
                    ctx["guardrail_stream"] = state

                    async def _evaluate_stream(text: str) -> dict[str, Any]:
                        return await self.guardrail.evaluate_stream_text(
                            text, snapshot=snapshot, stage="response", model=requested_model,
                            request_id=logged["id"],
                        )

                    def _finalize_stream(st) -> None:
                        self.guardrail.finalize_stream_events(
                            st, tenant_id=tenant_id, request_id=logged["id"],
                            key_id=ctx.get("key_id"), model=requested_model,
                        )

                    body = guardrail_stream(
                        body, evaluate=_evaluate_stream, window_chars=snapshot["window_chars"],
                        state=state, request_id=logged["id"], on_finalize=_finalize_stream,
                    )
        try:
            body = convert_chat_sse(
                body,
                protocol=protocol,
                requested_model=requested_model,
            )
        except Exception as error:  # pragma: no cover - generator creation
            raise GatewayError(classify_failure(error), str(error)) from error
        if ctx.get("guardrail_stream") is not None:
            inner = body

            async def _guarded_finalizing_stream(source=inner, context=ctx):
                try:
                    async for chunk in source:
                        yield chunk
                finally:
                    finalizer = context.pop("_stream_finalizer", None)
                    if callable(finalizer):
                        finalizer()
                    closer = getattr(source, "aclose", None)
                    if callable(closer):
                        try:
                            await closer()
                        except Exception:  # noqa: BLE001, S110
                            pass

            body = _guarded_finalizing_stream()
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


class _NoCandidate(RuntimeError):
    def __init__(
        self, message: str, excluded: list[dict[str, Any]], *, status_code: int = 400,
        failure_class: str | None = None,
    ) -> None:
        super().__init__(message)
        self.excluded = excluded
        self.status_code = status_code
        self.failure_class = failure_class


def _known_upstream_error(error: BaseException) -> bool:
    if isinstance(error, (GatewayError, GatewayUpstreamError, httpx.HTTPError)):
        return True
    if isinstance(error, (asyncio.TimeoutError, TimeoutError, ConnectionError, OSError)):
        return True
    failure_class = getattr(error, "failure_class", None)
    if isinstance(failure_class, str):
        return True
    return getattr(error, "status_code", None) is not None


def last_class(attempts: list[dict[str, Any]]) -> str | None:
    for item in reversed(attempts):
        if item.get("status") == "error" and item.get("class"):
            return str(item["class"])
    return None


def _attempt(
    resolved,
    error: Exception | None = None,
    *,
    failure_class: str | None = None,
    duration_ms: int | None = None,
) -> dict[str, Any]:
    attempt = {
        "account_id": resolved.account_id,
        "provider": resolved.provider,
        "account": resolved.account_name,
        "model": resolved.model_id,
        "status": "ok" if error is None else "error",
        "class": failure_class if error is not None else None,
        "duration_ms": duration_ms,
    }
    if error is not None:
        attempt["error"] = scrub_error_text(str(error))
        status = getattr(error, "status_code", None)
        if status is not None:
            attempt["status_code"] = status
    return attempt


def _retryable(error: Exception) -> bool:
    return is_retryable(error)


def _requirements(canonical: dict[str, Any], reasoning_effort: str | None) -> dict[str, Any]:
    estimated = 0
    for message in canonical.get("messages", []):
        estimated += len(json.dumps(message, ensure_ascii=False)) // 4
    estimated += int(canonical.get("max_tokens") or 0)
    requires_vision = False
    for message in canonical.get("messages", []):
        content = message.get("content")
        if isinstance(content, list):
            for part in content:
                if isinstance(part, dict) and part.get("type") in {"image_url", "image"}:
                    requires_vision = True
    return {
        "estimated_tokens": estimated,
        "requires_tools": bool(canonical.get("tools")),
        "requires_vision": requires_vision,
        "requires_thinking": bool(reasoning_effort),
    }


def _routing_trace(
    decision,
    attempts,
    selected,
    error=None,
    excluded: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    failure_class = classify_failure(error) if error is not None else None
    if decision is None:
        return {
            "attempts": attempts,
            "selected_account": None,
            "error": scrub_error_text(str(error)) if error else None,
            "error_class": failure_class,
            "excluded": excluded or [],
        }
    trace = dict(decision.trace)
    if excluded is not None:
        trace["excluded"] = excluded
    trace.update(
        {
            "attempts": attempts,
            "selected_account": selected.account_name if selected else None,
            "selected_model": selected.model_id if selected else None,
            "error": scrub_error_text(str(error)) if error else None,
            "error_class": failure_class,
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
