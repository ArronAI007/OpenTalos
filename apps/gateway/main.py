"""FastAPI entry point for the OpenAI-compatible local gateway."""

from __future__ import annotations

import json
import os
import re
import sys
import uuid
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException, Request
from fastapi.exception_handlers import request_validation_exception_handler
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, StreamingResponse
from pydantic import BaseModel, ConfigDict, Field
from apps.runtime_paths import resource_root, user_data_dir

_RESOURCE_ROOT = resource_root()
_DATA_ROOT = user_data_dir()
_PACKAGES_DIR = _RESOURCE_ROOT / "packages"
if str(_PACKAGES_DIR) not in sys.path:
    sys.path.insert(0, str(_PACKAGES_DIR))

from gateway.errors import GatewayError, scrub_error_text  # noqa: E402
from governance_platform.errors import GovernanceError  # noqa: E402
from gateway.resolver import ModelResolutionError  # noqa: E402
from gateway.routing import RoutingError  # noqa: E402
from gateway.middleware import GatewayMiddlewarePipeline  # noqa: E402
from gateway.service import GatewayService  # noqa: E402
from gateway.upstream import GatewayUpstreamError  # noqa: E402
from gateway_access.store import (  # noqa: E402
    GatewayAccessDeniedError,
    GatewayAccessStore,
)
from model_platform.control_plane import ControlPlaneStore  # noqa: E402
from plugin_platform.middleware import PluginMiddleware  # noqa: E402
from plugin_platform.provider import (  # noqa: E402
    PluginCommandRunner,
    PluginProviderUpstream,
)
from plugin_platform.store import PluginIntegrityError, PluginStore  # noqa: E402
from privacy.engine import PrivacyEngine  # noqa: E402
from privacy.store import PrivacyStore  # noqa: E402


class ChatCompletionBody(BaseModel):
    model_config = ConfigDict(extra="allow")

    model: str = Field(min_length=1)
    messages: list[dict[str, Any]] = Field(min_length=1)
    stream: bool = False


class ResponsesBody(BaseModel):
    model_config = ConfigDict(extra="allow")

    model: str = Field(min_length=1)
    input: str | list[dict[str, Any]]
    stream: bool = False


class AnthropicMessagesBody(BaseModel):
    model_config = ConfigDict(extra="allow")

    model: str = Field(min_length=1)
    messages: list[dict[str, Any]] = Field(min_length=1)
    max_tokens: int = Field(default=4096, ge=1)
    stream: bool = False


class GeminiGenerateBody(BaseModel):
    model_config = ConfigDict(extra="allow")

    contents: list[dict[str, Any]] = Field(min_length=1)


class EmbeddingsBody(BaseModel):
    model_config = ConfigDict(extra="allow")

    model: Any = None
    input: Any = None
    encoding_format: Any = "float"
    dimensions: Any = None
    stream: Any = False


_CLIENT_HEADER = "x-opentalos-client"
_DEFAULT_LOCAL_TOKEN = "opentalos-local"
_CORRELATION_HEADERS = {
    "session_id": "x-opentalos-session-id",
    "turn_id": "x-opentalos-turn-id",
    "agent_run_id": "x-opentalos-agent-run-id",
    "parent_request_id": "x-opentalos-parent-request-id",
}


def _correlation(request: Request) -> dict[str, str]:
    values: dict[str, str] = {}
    for key, header in _CORRELATION_HEADERS.items():
        raw = request.headers.get(header, "").strip()
        if raw and len(raw) <= 128:
            values[key] = raw
    attempt = request.headers.get("x-opentalos-attempt", "").strip()
    if attempt.isdigit() and int(attempt) >= 1:
        values["attempt"] = attempt
    return values


_REQUEST_ID_RE = re.compile(r"^[A-Za-z0-9._:-]{1,64}$")


def _incoming_request_id(request: Request) -> str | None:
    for header in ("x-request-id", "x-opentalos-request-id"):
        raw = request.headers.get(header, "").strip()
        if raw and _REQUEST_ID_RE.fullmatch(raw):
            return raw
    return None


def _gateway_ctx(request: Request) -> dict[str, Any]:
    ctx = getattr(request.state, "gateway_ctx", None)
    if ctx is None:
        ctx = {"request_id": _incoming_request_id(request), "warnings": []}
        request.state.gateway_ctx = ctx
    return ctx
_CLIENT_HEADER = "x-opentalos-client"
_DEFAULT_LOCAL_TOKEN = "opentalos-local"


def _request_client_name(request: Request, principal: dict[str, Any]) -> str:
    raw = (
        request.headers.get(_CLIENT_HEADER, "")
        if principal.get("local")
        else str(principal.get("name") or "")
    )
    clean = re.sub(r"[^A-Za-z0-9._-]+", "-", raw.strip())[:64].strip("-")
    return clean or ("opentalos-local" if principal.get("local") else "gateway-key")


def create_app(
    service: GatewayService | None = None,
    *,
    access_store: GatewayAccessStore | None = None,
    billing_service=None,
    governance_service=None,
    guardrail_service=None,
) -> FastAPI:
    database = Path(os.environ.get("OPENTALOS_DB_PATH", _DATA_ROOT / "chat.db"))
    from release_platform.migrations import startup_guard

    startup_guard(database.parent)
    privacy_store = PrivacyStore(database)
    plugin_store = PluginStore(
        Path(os.environ.get("OPENTALOS_PLUGINS_DIR", _DATA_ROOT / "plugins"))
    )
    middleware_plugins = []
    plugin_upstreams = {}
    for plugin in plugin_store.list_plugins(enabled_only=True):
        try:
            plugin_store.verify(plugin["id"])
        except PluginIntegrityError:
            continue
        runner = PluginCommandRunner(plugin_store.root / plugin["id"])
        if plugin["type"] == "middleware":
            middleware_plugins.append(PluginMiddleware(plugin, runner=runner))
        elif plugin["type"] == "provider":
            plugin_upstreams[f"plugin:{plugin['id']}"] = PluginProviderUpstream(
                plugin,
                runner=runner,
            )
    privacy_engine = PrivacyEngine(
        privacy_store,
        settings_loader=privacy_store.get_settings,
    )
    gateway = service or GatewayService(
        ControlPlaneStore(database),
        upstreams=plugin_upstreams,
        privacy=privacy_engine,
        middleware=GatewayMiddlewarePipeline(
            middleware_plugins,
            timeout_seconds=float(os.environ.get("OPENTALOS_PLUGIN_TIMEOUT", "2")),
            fail_open=True,
        ),
    )
    access = access_store or GatewayAccessStore(database)
    app = FastAPI(title="OpenTalos Gateway")
    origins = [
        origin.strip()
        for origin in os.environ.get(
            "GATEWAY_CORS_ORIGINS",
            "http://127.0.0.1:3010,http://localhost:3010",
        ).split(",")
        if origin.strip()
    ]
    app.add_middleware(
        CORSMiddleware,
        allow_origins=origins,
        allow_methods=["*"],
        allow_headers=["*"],
    )
    billing = billing_service
    if billing is None and os.environ.get("OPENTALOS_BILLING_ENABLED") == "1":
        from billing_platform.service import BillingService

        billing = BillingService(database, control_store=gateway.store)
    governance = governance_service
    if governance is None and billing is not None:
        from governance_platform.service import GovernanceService

        governance = GovernanceService(database, billing=billing, access_store=access)
    guardrail = guardrail_service
    if guardrail is None and billing is not None:
        from guardrail_platform.service import GuardrailService

        guardrail = GuardrailService(
            database, billing=billing, privacy_store=privacy_store,
            privacy_engine=getattr(gateway, "privacy", None) or privacy_engine,
            plugin_store=plugin_store,
        )
    if guardrail is not None and getattr(gateway, "guardrail", None) is None:
        gateway.guardrail = guardrail
    app.state.gateway = gateway
    app.state.access_store = access
    app.state.privacy_store = privacy_store
    app.state.plugin_store = plugin_store
    app.state.billing = billing
    app.state.governance = governance
    app.state.guardrail = guardrail

    def _set_guardrail_context(request: Request, current: dict[str, Any]) -> None:
        ctx = _gateway_ctx(request)
        ctx["tenant_id"] = current.get("tenant_id") or (
            billing.default_tenant_id() if billing is not None else None
        )
        ctx["key_id"] = None if current.get("local") else current.get("id")

    def _governance_gateway_error(error):
        from gateway.errors import FAILURE_CLASSES

        code = error.code if error.code in FAILURE_CLASSES else "invalid_request"
        extra = dict(getattr(error, "extra", {}) or {})
        if getattr(error, "limit_type", None) and "limit_type" not in extra:
            extra["limit_type"] = error.limit_type
        if getattr(error, "retry_after", None) is not None:
            extra.setdefault("retry_after", error.retry_after)
        if getattr(error, "reset_at", None):
            extra.setdefault("reset_at", error.reset_at)
        return GatewayError(
            code, error.detail, status_code=error.status_code,
            headers=dict(getattr(error, "headers", {}) or {}), extra=extra,
        )

    def _prepare_governance(request: Request, current: dict[str, Any], model: str):
        if governance is None or current.get("local"):
            return None
        from governance_platform.errors import GovernanceError

        ctx = _gateway_ctx(request)
        if not ctx.get("request_id"):
            ctx["request_id"] = uuid.uuid4().hex
        try:
            result = governance.gate.admit(current, model, request_id=ctx["request_id"])
        except GovernanceError as error:
            raise _governance_gateway_error(error) from error
        if result is not None:
            lease_id = result["lease"]["id"]

            def _on_attempt() -> None:
                try:
                    governance.gate.mark_started(lease_id)
                except GovernanceError as error:
                    raise _governance_gateway_error(error) from error

            ctx["on_upstream_attempt"] = _on_attempt
        return result

    def _candidate_filter_for(current: dict[str, Any], governance_result):
        base = candidate_filter(current)
        plan = (governance_result or {}).get("plan") if governance_result else None
        allowed = (plan or {}).get("allowed_models") or []
        if not allowed:
            return base
        from governance_platform.gate import candidate_allowed

        def filtered(resolved):
            if not base(resolved):
                return False
            return True if candidate_allowed(allowed, resolved) else "model_not_entitled"

        return filtered

    def _safe_finish(lease_id: str | None) -> None:
        if governance is None or not lease_id:
            return
        try:
            governance.gate.finish(lease_id)
        except Exception:  # noqa: BLE001, S110 - release failure must not mask response
            pass

    def _precheck_billing(
        request: Request,
        principal: dict[str, Any],
        payload: dict[str, Any],
        model: str,
        *,
        embedding: bool = False,
    ) -> None:
        if billing is None:
            return
        ctx = _gateway_ctx(request)
        if not ctx.get("request_id"):
            ctx["request_id"] = uuid.uuid4().hex
        try:
            reservation = billing.precheck(
                principal,
                payload,
                model,
                request_id=ctx["request_id"],
                key_id=None if principal.get("local") else principal.get("id"),
                embedding=embedding,
            )
        except Exception as error:
            from billing_platform.auth import BillingError

            if isinstance(error, BillingError):
                if governance is not None:
                    governance.record_billing_denial(
                        principal, model, ctx.get("request_id"), error
                    )
                code = error.code or "all_candidates_failed"
                if code not in {
                    "pricing_missing", "insufficient_balance", "tenant_suspended", "budget_exhausted",
                }:
                    code = "invalid_request"
                raise GatewayError(code, error.detail, status_code=error.status_code) from error
            raise
        from billing_platform.service import attach_billing_context

        attach_billing_context(ctx, billing, reservation)


    @app.middleware("http")
    async def request_context_middleware(request: Request, call_next):
        ctx = _gateway_ctx(request)
        response = await call_next(request)
        rid = ctx.get("request_id")
        if rid:
            response.headers["X-OpenTalos-Request-Id"] = rid
            if request.headers.get("x-request-id"):
                response.headers["X-Request-Id"] = rid
        warnings = ctx.get("warnings") or []
        if warnings:
            response.headers["X-OpenTalos-Warnings"] = json.dumps(
                warnings, ensure_ascii=False
            )[:1024]
        return response

    @app.exception_handler(RequestValidationError)
    async def embeddings_validation_error_handler(request: Request, exc: RequestValidationError):
        if request.url.path != "/v1/embeddings":
            return await request_validation_exception_handler(request, exc)
        ctx = _gateway_ctx(request)
        rid = ctx.get("request_id") or uuid.uuid4().hex
        ctx["request_id"] = rid
        body = {
            "detail": "invalid embedding request",
            "error": {"class": "invalid_request", "request_id": rid},
        }
        return JSONResponse(
            status_code=400,
            content=body,
            headers={"X-OpenTalos-Request-Id": rid},
        )

    @app.exception_handler(GatewayError)
    async def gateway_error_handler(request: Request, exc: GatewayError):
        ctx = _gateway_ctx(request)
        rid = exc.request_id or ctx.get("request_id") or ""
        error_body: dict[str, Any] = {"class": exc.failure_class, "request_id": rid}
        if exc.attempts:
            error_body["attempts"] = exc.attempts
        if getattr(exc, "extra", None):
            error_body.update(exc.extra)
        body: dict[str, Any] = {"detail": exc.detail, "error": error_body}
        headers = dict(getattr(exc, "headers", {}) or {})
        if rid:
            headers["X-OpenTalos-Request-Id"] = rid
        if rid and request.headers.get("x-request-id"):
            headers["X-Request-Id"] = rid
        return JSONResponse(status_code=exc.status_code, content=body, headers=headers)

    def principal(request: Request, scope: str) -> dict[str, Any]:
        authorization = request.headers.get("authorization")
        sharing = access.get_sharing()
        require_key = (
            os.environ.get("OPENTALOS_GATEWAY_REQUIRE_KEY", "0") == "1"
            or sharing["enabled"]
        )
        local_token = os.environ.get("OPENTALOS_GATEWAY_LOCAL_TOKEN", _DEFAULT_LOCAL_TOKEN)
        if authorization:
            plaintext = (
                authorization.removeprefix("Bearer ").strip()
                if authorization.startswith("Bearer ")
                else ""
            )
            # 本机 Agent（OpenTalos Chat / Codex / Pi）使用固定 local token；只允许 loopback，
            # 防止开启共享后远程客户端拿它冒充本机管理员。命名 key 仍然走完整校验。
            if plaintext and plaintext == local_token and _is_loopback_client(request):
                current = access.local_principal()
            else:
                current = access.authenticate(authorization)
        elif require_key and not _is_loopback_client(request):
            raise GatewayAccessDeniedError("Gateway key is required")
        else:
            current = access.local_principal()
        access.require(current, scope=scope)
        return current

    def candidate_filter(current: dict[str, Any]):
        return lambda resolved: access.allows_account(
            current,
            account_id=resolved.account_id,
            account_name=resolved.account_name,
            provider=resolved.provider,
        )

    @app.get("/health")
    async def health() -> dict:
        return {"status": "ok", "service": "gateway"}


    @app.get("/healthz")
    async def healthz() -> dict:
        from release_platform import service_manager

        components: dict[str, str] = {}
        try:
            database = Path(os.environ.get("OPENTALOS_DB_PATH", _DATA_ROOT / "chat.db"))
            components["database"] = "ok" if database.parent.exists() else "error"
        except Exception:  # noqa: BLE001
            components["database"] = "error"
        components["gateway"] = "ok"
        try:
            caps = service_manager.capabilities()
            if caps.get("available"):
                sm = service_manager.status(use_cache=True)
                service_mode = {
                    "available": True,
                    "installed": bool(sm.get("installed")),
                    "running": bool(sm.get("running")),
                }
            else:
                service_mode = {"available": False, "installed": False, "running": False}
        except Exception:  # noqa: BLE001
            service_mode = {"available": False, "installed": False, "running": False}
        last_error = gateway.request_log.latest_error()
        status = "ok" if all(value == "ok" for value in components.values()) else "degraded"
        from release_platform.version import app_version

        try:
            from identity_platform.service import health_for_db

            identity = health_for_db(database)
        except Exception as error:  # noqa: BLE001
            identity = {"degraded": True, "error": str(error)[:200]}
        return {
            "status": status,
            "version": os.environ.get("OPENTALOS_VERSION") or app_version(),
            "components": components,
            "service_mode": service_mode,
            "identity": identity,
            "last_error": scrub_error_text(last_error) if last_error else None,
        }

    @app.get("/v1/models")
    async def models(request: Request) -> dict:
        try:
            principal(request, "models.read")
        except GatewayAccessDeniedError as error:
            raise HTTPException(error.status_code, str(error)) from error
        return {"object": "list", "data": gateway.models()}

    @app.post("/v1/embeddings")
    async def embeddings(body: EmbeddingsBody, request: Request):
        from gateway.embeddings import validate_embedding_payload

        payload = body.model_dump(exclude_none=True)
        client = request.client.host if request.client else None
        session_key = _session_key(request)
        correlation = _correlation(request)
        reservation = None
        governance_result = None
        governance_lease = None
        settle_status = "error"
        try:
            current = principal(request, "chat.read")
            _set_guardrail_context(request, current)
            client_name = _request_client_name(request, current)
            payload = validate_embedding_payload(
                payload, gateway.store.get_embedding_config()
            )
            model = payload["model"]
            governance_result = _prepare_governance(request, current, model)
            if governance_result is not None:
                governance_lease = governance_result["lease"]["id"]
            reservation = access.reserve(current, model=model)
            _precheck_billing(request, current, payload, model, embedding=True)
            response = await gateway.embed(
                payload,
                client=client,
                client_name=client_name,
                session_key=session_key,
                candidate_filter=_candidate_filter_for(current, governance_result),
                correlation=correlation,
                request_id=_gateway_ctx(request).get("request_id"),
                request_context=_gateway_ctx(request),
            )
            _settle_complete(access, reservation, response)
            reservation = None
            return response
        except GovernanceError as error:
            raise _governance_gateway_error(error) from error
        except GatewayAccessDeniedError as error:
            settle_status = "denied"
            raise HTTPException(error.status_code, str(error)) from error
        except GatewayError:
            raise
        except GatewayUpstreamError as error:
            raise HTTPException(error.status_code, error.detail) from error
        finally:
            if reservation is not None:
                access.settle(reservation, status=settle_status)
            _safe_finish(governance_lease)

    @app.post("/v1/chat/completions")
    async def chat_completions(body: ChatCompletionBody, request: Request):
        payload = body.model_dump(exclude_none=True)
        client = request.client.host if request.client else None
        session_key = _session_key(request)
        correlation = _correlation(request)
        reservation = None
        governance_result = None
        governance_lease = None
        settle_status = "error"
        try:
            current = principal(request, "chat.read")
            _set_guardrail_context(request, current)
            client_name = _request_client_name(request, current)
            governance_result = _prepare_governance(request, current, body.model)
            if governance_result is not None:
                governance_lease = governance_result["lease"]["id"]
            reservation = access.reserve(
                current,
                model=body.model,
            )
            _precheck_billing(request, current, payload, body.model)
            if body.stream:
                stream = await gateway.stream(
                    payload,
                    client=client,
                    client_name=client_name,
                    protocol="openai-chat",
                    session_key=session_key,
                    candidate_filter=_candidate_filter_for(current, governance_result),
                    correlation=correlation,
                    request_id=_gateway_ctx(request).get("request_id"),
                    request_context=_gateway_ctx(request),
                )
                stream_reservation = reservation
                reservation = None  # 所有权移交 _settled_stream，由它按流结果结算
                stream_lease = governance_lease
                governance_lease = None
                body_iterator = _settled_stream(
                    stream.body,
                    access,
                    stream_reservation,
                    governance,
                    stream_lease,
                )
                return StreamingResponse(
                    body_iterator,
                    media_type="text/event-stream",
                    headers={
                        "Cache-Control": "no-cache",
                        "X-Accel-Buffering": "no",
                    },
                )
            response = await gateway.complete(
                payload,
                client=client,
                client_name=client_name,
                protocol="openai-chat",
                session_key=session_key,
                candidate_filter=_candidate_filter_for(current, governance_result),
                correlation=correlation,
                request_id=_gateway_ctx(request).get("request_id"),
                request_context=_gateway_ctx(request),
            )
            _settle_complete(access, reservation, response)
            reservation = None
            return response
        except GovernanceError as error:
            raise _governance_gateway_error(error) from error
        except GatewayAccessDeniedError as error:
            settle_status = "denied"
            raise HTTPException(error.status_code, str(error)) from error
        except ModelResolutionError as error:
            raise HTTPException(404, str(error)) from error
        except RoutingError as error:
            raise HTTPException(404, str(error)) from error
        except GatewayError:
            raise
        except GatewayUpstreamError as error:
            raise HTTPException(error.status_code, error.detail) from error
        finally:
            # 未预期的异常（例如全部上游连接失败后抛出的原始 httpx 错误）也必须归还并发额度。
            if reservation is not None:
                access.settle(reservation, status=settle_status)
            _safe_finish(governance_lease)

    @app.post("/v1/responses")
    async def responses(body: ResponsesBody, request: Request):
        payload = body.model_dump(exclude_none=True)
        client = request.client.host if request.client else None
        session_key = _session_key(request)
        correlation = _correlation(request)
        reservation = None
        governance_result = None
        governance_lease = None
        settle_status = "error"
        try:
            current = principal(request, "chat.read")
            _set_guardrail_context(request, current)
            client_name = _request_client_name(request, current)
            governance_result = _prepare_governance(request, current, body.model)
            if governance_result is not None:
                governance_lease = governance_result["lease"]["id"]
            reservation = access.reserve(current, model=body.model)
            _precheck_billing(request, current, payload, body.model)
            if body.stream:
                stream = await gateway.stream(
                    payload,
                    client=client,
                    client_name=client_name,
                    protocol="openai-responses",
                    session_key=session_key,
                    candidate_filter=_candidate_filter_for(current, governance_result),
                    correlation=correlation,
                    request_id=_gateway_ctx(request).get("request_id"),
                    request_context=_gateway_ctx(request),
                )
                stream_reservation = reservation
                reservation = None
                stream_lease = governance_lease
                governance_lease = None
                return StreamingResponse(
                    _settled_stream(stream.body, access, stream_reservation, governance, stream_lease),
                    media_type="text/event-stream",
                    headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
                )
            response = await gateway.complete(
                payload,
                client=client,
                client_name=client_name,
                protocol="openai-responses",
                session_key=session_key,
                candidate_filter=_candidate_filter_for(current, governance_result),
                correlation=correlation,
                request_id=_gateway_ctx(request).get("request_id"),
                request_context=_gateway_ctx(request),
            )
            _settle_complete(access, reservation, response)
            reservation = None
            return response
        except GovernanceError as error:
            raise _governance_gateway_error(error) from error
        except GatewayAccessDeniedError as error:
            settle_status = "denied"
            raise HTTPException(error.status_code, str(error)) from error
        except ModelResolutionError as error:
            raise HTTPException(404, str(error)) from error
        except RoutingError as error:
            raise HTTPException(404, str(error)) from error
        except GatewayError:
            raise
        except GatewayUpstreamError as error:
            raise HTTPException(error.status_code, error.detail) from error
        finally:
            if reservation is not None:
                access.settle(reservation, status=settle_status)
            _safe_finish(governance_lease)

    @app.post("/v1/messages")
    async def anthropic_messages(body: AnthropicMessagesBody, request: Request):
        payload = body.model_dump(exclude_none=True)
        client = request.client.host if request.client else None
        session_key = _session_key(request)
        correlation = _correlation(request)
        reservation = None
        governance_result = None
        governance_lease = None
        settle_status = "error"
        try:
            current = principal(request, "chat.read")
            _set_guardrail_context(request, current)
            client_name = _request_client_name(request, current)
            governance_result = _prepare_governance(request, current, body.model)
            if governance_result is not None:
                governance_lease = governance_result["lease"]["id"]
            reservation = access.reserve(current, model=body.model)
            _precheck_billing(request, current, payload, body.model)
            if body.stream:
                stream = await gateway.stream(
                    payload,
                    client=client,
                    client_name=client_name,
                    protocol="anthropic-messages",
                    session_key=session_key,
                    candidate_filter=_candidate_filter_for(current, governance_result),
                    correlation=correlation,
                    request_id=_gateway_ctx(request).get("request_id"),
                    request_context=_gateway_ctx(request),
                )
                stream_reservation = reservation
                reservation = None
                stream_lease = governance_lease
                governance_lease = None
                return StreamingResponse(
                    _settled_stream(stream.body, access, stream_reservation, governance, stream_lease),
                    media_type="text/event-stream",
                    headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
                )
            response = await gateway.complete(
                payload,
                client=client,
                client_name=client_name,
                protocol="anthropic-messages",
                session_key=session_key,
                candidate_filter=_candidate_filter_for(current, governance_result),
                correlation=correlation,
                request_id=_gateway_ctx(request).get("request_id"),
                request_context=_gateway_ctx(request),
            )
            _settle_complete(access, reservation, response)
            reservation = None
            return response
        except GovernanceError as error:
            raise _governance_gateway_error(error) from error
        except GatewayAccessDeniedError as error:
            settle_status = "denied"
            raise HTTPException(error.status_code, str(error)) from error
        except ModelResolutionError as error:
            raise HTTPException(404, str(error)) from error
        except RoutingError as error:
            raise HTTPException(404, str(error)) from error
        except GatewayError:
            raise
        except GatewayUpstreamError as error:
            raise HTTPException(error.status_code, error.detail) from error
        finally:
            if reservation is not None:
                access.settle(reservation, status=settle_status)
            _safe_finish(governance_lease)

    @app.post("/v1beta/models/{model_path:path}")
    async def gemini_generate(
        model_path: str,
        body: GeminiGenerateBody,
        request: Request,
    ):
        if model_path.endswith(":streamGenerateContent"):
            model = model_path[: -len(":streamGenerateContent")]
            stream_request = True
        elif model_path.endswith(":generateContent"):
            model = model_path[: -len(":generateContent")]
            stream_request = False
        else:
            raise HTTPException(404, "unknown Gemini endpoint")
        payload = body.model_dump(exclude_none=True)
        payload["model"] = model
        payload["stream"] = stream_request
        client = request.client.host if request.client else None
        session_key = _session_key(request)
        correlation = _correlation(request)
        reservation = None
        governance_result = None
        governance_lease = None
        settle_status = "error"
        try:
            current = principal(request, "chat.read")
            _set_guardrail_context(request, current)
            client_name = _request_client_name(request, current)
            governance_result = _prepare_governance(request, current, model)
            if governance_result is not None:
                governance_lease = governance_result["lease"]["id"]
            reservation = access.reserve(current, model=model)
            _precheck_billing(request, current, payload, model)
            if stream_request:
                stream = await gateway.stream(
                    payload,
                    client=client,
                    client_name=client_name,
                    protocol="gemini",
                    session_key=session_key,
                    candidate_filter=_candidate_filter_for(current, governance_result),
                    correlation=correlation,
                    request_id=_gateway_ctx(request).get("request_id"),
                    request_context=_gateway_ctx(request),
                )
                stream_reservation = reservation
                reservation = None
                stream_lease = governance_lease
                governance_lease = None
                return StreamingResponse(
                    _settled_stream(stream.body, access, stream_reservation, governance, stream_lease),
                    media_type="text/event-stream",
                    headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
                )
            response = await gateway.complete(
                payload,
                client=client,
                client_name=client_name,
                protocol="gemini",
                session_key=session_key,
                candidate_filter=_candidate_filter_for(current, governance_result),
                correlation=correlation,
                request_id=_gateway_ctx(request).get("request_id"),
                request_context=_gateway_ctx(request),
            )
            _settle_complete(access, reservation, response)
            reservation = None
            return response
        except GovernanceError as error:
            raise _governance_gateway_error(error) from error
        except GatewayAccessDeniedError as error:
            settle_status = "denied"
            raise HTTPException(error.status_code, str(error)) from error
        except ModelResolutionError as error:
            raise HTTPException(404, str(error)) from error
        except RoutingError as error:
            raise HTTPException(404, str(error)) from error
        except GatewayError:
            raise
        except GatewayUpstreamError as error:
            raise HTTPException(error.status_code, error.detail) from error
        finally:
            if reservation is not None:
                access.settle(reservation, status=settle_status)
            _safe_finish(governance_lease)

    @app.get("/v1/magpie/requests")
    async def requests(limit: int = 50) -> dict:
        return {"requests": gateway.list_requests(limit=limit)}

    @app.get("/v1/magpie/usage")
    async def usage() -> dict:
        return gateway.usage_summary()

    return app


def _session_key(request: Request) -> str | None:
    return (
        request.headers.get("x-magpie-session")
        or request.headers.get("x-session-id")
    )


def _is_loopback_client(request: Request) -> bool:
    host = request.client.host if request.client else ""
    return host in {"127.0.0.1", "::1", "localhost", "testclient"}


def _settle_complete(
    access: GatewayAccessStore,
    reservation: dict[str, Any],
    response: dict[str, Any],
) -> None:
    usage = response.get("usage") or {}
    access.settle(
        reservation,
        status="ok",
        input_tokens=int(usage.get("prompt_tokens") or usage.get("input_tokens") or 0),
        output_tokens=int(
            usage.get("completion_tokens") or usage.get("output_tokens") or 0
        ),
    )


async def _settled_stream(
    source,
    access: GatewayAccessStore,
    reservation: dict[str, Any],
    governance=None,
    lease_id: str | None = None,
):
    status = "ok"
    try:
        async for chunk in source:
            yield chunk
    except Exception:
        status = "error"
        raise
    finally:
        access.settle(reservation, status=status)
        if governance is not None and lease_id:
            try:
                governance.gate.finish(lease_id)
            except Exception:  # noqa: BLE001, S110
                pass


app = create_app()
