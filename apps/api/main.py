"""聊天会话 API：浏览器前端（apps/web）的唯一后端。启动方式见 scripts/start.sh。"""
import asyncio
import datetime
import base64
import contextlib
import json
import logging
import os
import re
import sys
import time
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, File, HTTPException, Query, Request, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import HTMLResponse, PlainTextResponse, StreamingResponse
from pydantic import BaseModel, Field
from apps.runtime_paths import resource_root, user_data_dir

_RESOURCE_ROOT = resource_root()
_DATA_ROOT = user_data_dir()
_PACKAGES_DIR = _RESOURCE_ROOT / "packages"
if str(_PACKAGES_DIR) not in sys.path:
    sys.path.insert(0, str(_PACKAGES_DIR))

from agentgen import AgentGenerationError, generate_agent_spec  # noqa: E402
from agent_platform import (  # noqa: E402
    AgentDiscovery,
    AgentPlatformService,
    AgentPlatformStore,
    LocalSessionService,
    SessionUsageScanner,
    load_catalog,
)
from agent_platform_routes import create_agent_platform_router  # noqa: E402
from attachments import (  # noqa: E402
    AttachmentError,
    MAX_ATTACHMENT_BYTES,
    ProjectFileStore,
    TaskAttachmentStore,
    is_supported_text_name,
)
from knowledge import KnowledgeIndex  # noqa: E402
from db import ChatStore  # noqa: E402
from gateway_access.store import GatewayAccessStore  # noqa: E402
from mcp.client import (
    MCPClient,
    MCPConfigValidationError,
    MCPConnectionError,
    validate_server_config,
)  # noqa: E402
from media_platform.backends import OpenAIImageBackend  # noqa: E402
from media_platform.backends import configured_image_model  # noqa: E402
from media_platform.service import MediaGenerationService, MediaStore  # noqa: E402
from media_platform.tools import ImageGenerationTool  # noqa: E402
from m7_routes import create_m7_router  # noqa: E402
from mcp.oauth.callback import PendingCallbackRegistry  # noqa: E402
from runtime import ChatRuntime  # noqa: E402
from model_control import create_model_control_router  # noqa: E402
from desktop_routes import create_desktop_router
from sync_routes import create_sync_router
from billing_routes import create_billing_router
from identity_routes import create_identity_router
from governance_routes import create_governance_router
from guardrail_routes import create_guardrail_router
from identity_platform.service import IdentityService
from billing_platform.service import BillingService
from sync_platform.scopes import apply_backup, collect_backup, save_pre_restore
from apps.desktop import notifications
from sync_platform.service import SyncService, auto_backup_due, run_scheduled_backup
from settings_routes import create_settings_router  # noqa: E402
from model_platform.control_plane import ControlPlaneStore  # noqa: E402
from model_platform.app_settings import AppSettingsStore  # noqa: E402
from model_platform.quota_readers import ProviderQuotaReader  # noqa: E402
from agent_runtime.sessions import SessionStore  # noqa: E402
from session_routes import create_session_router  # noqa: E402
from capability_routes import create_capability_router  # noqa: E402
from external_agent_routes import create_external_agent_router  # noqa: E402
from model_platform.otlp import export_usage_otlp  # noqa: E402
from model_platform.usage_alerts import check_usage_alerts  # noqa: E402
from gateway.request_log import GatewayRequestLog  # noqa: E402
from model_platform.discovery import ModelDiscovery  # noqa: E402
from local_session_routes import create_local_session_router  # noqa: E402
from plugin_platform.store import PluginStore  # noqa: E402
from privacy.engine import PrivacyEngine  # noqa: E402
from privacy.store import PrivacyStore  # noqa: E402
from observability import configure_logging, metrics  # noqa: E402
from observability.run_index import list_run_summaries  # noqa: E402
from release_routes import create_release_router  # noqa: E402
from skill.discovery import discover_skills, list_skill_directories, list_skill_files  # noqa: E402
from skill.frontmatter import extract_frontmatter_text, parse_frontmatter  # noqa: E402
from skill.github_import import (  # noqa: E402
    GithubImportError,
    import_github_skills,
    scan_github_repo,
    validate_repo_url,
)
from skill.my_skills import add_my_skill, load_my_skills, remove_my_skill  # noqa: E402
from skill.skill_tags import load_tags  # noqa: E402
from skill.skill_upload import MAX_UPLOAD_BYTES, SkillUploadError, extract_uploaded_skill  # noqa: E402
from skill.skill_usage import load_usage  # noqa: E402
from subscriptions.service import SubscriptionInventory  # noqa: E402
from subscriptions.store import SubscriptionStore  # noqa: E402
from websearch.deepseek_search import DeepSeekSearchClient  # noqa: E402
from websearch.fetch import WebFetchService, WebFetchTool  # noqa: E402
from websearch.key_rotation import RotatingTavilyClient, SearchKeyStore  # noqa: E402
from websearch.tools import WebExtractorTool, WebSearchTool  # noqa: E402

# 技能是仓库 skills/ 下的文件系统目录（pi 式方案，无独立服务）；
# my_skills/tags/usage 这些可变状态落在 .data/ 下。测试按需 monkeypatch 这几个模块级常量。
_SKILLS_ROOT = _RESOURCE_ROOT / "skills"
_MY_SKILLS_PATH = _DATA_ROOT / "my_skills.json"
_SKILL_TAGS_PATH = _DATA_ROOT / "skill_tags.json"
_SKILL_USAGE_PATH = _DATA_ROOT / "skill_usage.json"

# 进程启动即装好结构化日志（JSON 行到 stderr）；级别取 LOG_LEVEL（默认 INFO）。
configure_logging()


class CreateTaskRequest(BaseModel):
    agent_id: str | None = None
    # Evaluation runners can ask for a larger ReAct budget without changing
    # the default used by normal conversations.
    max_steps: int | None = Field(default=None, ge=1, le=100)


class GenerateAgentRequest(BaseModel):
    prompt: str


class AgentDraft(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    description: str = Field(default="", max_length=500)
    system_prompt: str = Field(min_length=1, max_length=8000)
    skills: list[str] = Field(default_factory=list)
    source_prompt: str = Field(default="", max_length=500)


class PostMessageRequest(BaseModel):
    content: str


class UpdateTaskRequest(BaseModel):
    # 字段均可选但至少要有一个；布尔 flag 与 _FLAG_FIELDS 一一对应，PATCH 端点统一循环装配。
    # project_id 不走 flag 通道：None 既是"未提供"又是"移出项目"的合法值，端点用
    # model_fields_set 区分（显式 null → SET NULL）。
    title: str | None = None
    pinned: bool | None = None
    starred: bool | None = None
    archived: bool | None = None
    project_id: str | None = None
    # 显式传 null = 解绑自建 Agent 退回默认；与 project_id 一样用 model_fields_set 区分
    # "未提供"与"显式清空"。
    agent_id: str | None = None


class CreateProjectRequest(BaseModel):
    name: str


class GithubScanBody(BaseModel):
    repo_url: str


class GithubImportBody(BaseModel):
    repo_url: str
    relative_paths: list[str]


class SkillUsageExamplesBody(BaseModel):
    description: str


class CreateMCPServerBody(BaseModel):
    name: str
    transport: str  # 'stdio' | 'http'
    command: str | None = None
    args: list[str] = []
    url: str | None = None
    env: dict[str, str] | None = None


class ApprovalDecisionBody(BaseModel):
    approved: bool


class UpdateMCPServerBody(BaseModel):
    enabled: bool


class CreateProviderConfigBody(BaseModel):
    name: str
    purpose: str  # 'chat' | 'embedding'
    backend: str | None = None  # purpose='chat' 时必填
    base_url: str | None = None
    api_key: str
    model_name: str


class UpdateProviderConfigBody(BaseModel):
    name: str | None = None
    base_url: str | None = None
    api_key: str | None = None
    model_name: str | None = None
    active: bool | None = None


class ForgetMemoriesBody(BaseModel):
    strategy: str  # 'importance_based' | 'time_based' | 'capacity_based'
    threshold: float = 0.3
    max_age_days: int = 30
    max_count: int = 1000


class CreateMemoryBody(BaseModel):
    content: str
    importance: float = 0.5


class ConsolidateMemoriesBody(BaseModel):
    similarity_threshold: float = 0.9


# 任务的布尔 flag 字段：PATCH 端点按下表统一装配，新增 flag 只需在此处与模型各加一行。
_FLAG_FIELDS = ("pinned", "starred", "archived")

# RunRecorder._new_session_id() 产出的精确格式；白名单校验，不合法直接 404，防止路径穿越。
_SESSION_ID_PATTERN = re.compile(r"^run-\d{8}-\d{6}-[0-9a-f]{4}$")


async def _quota_loop(control: ControlPlaneStore) -> None:
    last_run = 0.0
    while True:
        try:
            settings = AppSettingsStore(control).get()
            if settings.get("quota_refresh_mode") == "auto":
                interval = max(60, int(settings.get("quota_refresh_minutes", 30)) * 60)
                now = time.monotonic()
                if now - last_run >= interval:
                    reader = ProviderQuotaReader(
                        default_proxy=AppSettingsStore(control).effective_proxy()
                    )
                    for account in control.list_accounts():
                        if not account.get("enabled"):
                            continue
                        secret = control.get_account_secret(account["id"])
                        if secret is None:
                            continue
                        try:
                            readings = await reader.read(secret)
                            for reading in readings:
                                control.record_quota_snapshot(
                                    account["id"],
                                    window_name=reading.window_name,
                                    remaining=reading.remaining,
                                    limit_value=reading.limit_value,
                                    unit=reading.unit,
                                    reset_at=reading.reset_at,
                                )
                        except Exception:
                            pass
                    last_run = now
        except Exception:
            pass
        await asyncio.sleep(60)


async def _usage_alert_loop(control: ControlPlaneStore) -> None:
    interval = max(
        30.0,
        float(os.environ.get("OPENTALOS_ALERT_INTERVAL_SECONDS", "300")),
    )
    usage = GatewayRequestLog(control.path)
    while True:
        try:
            await check_usage_alerts(control, usage)
        except Exception:
            pass
        await asyncio.sleep(interval)


async def _otlp_loop(control: ControlPlaneStore) -> None:
    interval = max(
        30.0,
        float(os.environ.get("OPENTALOS_OTLP_INTERVAL_SECONDS", "300")),
    )
    usage = GatewayRequestLog(control.path)
    while True:
        try:
            settings = control.get_otlp_settings()
            if settings.get("enabled") and settings.get("endpoint"):
                await export_usage_otlp(control, usage)
        except Exception:
            pass
        await asyncio.sleep(interval)


async def _session_metadata_warmup() -> None:
    await asyncio.sleep(0.5)
    try:
        await asyncio.to_thread(scan_session_metadata)
    except Exception:
        pass


async def _session_usage_loop(control: ControlPlaneStore) -> None:
    interval = max(
        30.0,
        float(os.environ.get("OPENTALOS_SESSION_USAGE_INTERVAL_SECONDS", "60")),
    )
    scanner = SessionUsageScanner()
    usage = GatewayRequestLog(control.path)
    # Do not compete with the first page load: the ledger already has the
    # previous scan's rows, and a new scan can take seconds on large homes.
    await asyncio.sleep(
        max(5.0, float(os.environ.get("OPENTALOS_SESSION_USAGE_START_DELAY_SECONDS", "60")))
    )
    while True:
        try:
            rows = await asyncio.to_thread(scanner.scan, only_changed=True)
            await asyncio.to_thread(usage.import_session_usage, rows)
            prices = {item["model_id"]: item for item in control.list_model_prices()}
            await asyncio.to_thread(
                usage.reprice_usage, prices, control.get_price_currency()
            )
            await asyncio.to_thread(scan_session_metadata)
        except Exception:
            pass
        await asyncio.sleep(interval)


async def _warmup_loop(subscriptions: SubscriptionInventory) -> None:
    interval = max(
        5.0,
        float(os.environ.get("OPENTALOS_WARMUP_INTERVAL_SECONDS", "60")),
    )
    while True:
        try:
            async def refresh(account):
                await asyncio.to_thread(subscriptions.refresh, account["id"])

            await subscriptions.run_due_warmups(warm=refresh)
        except Exception:
            pass
        await asyncio.sleep(interval)


def _sse(event: dict) -> str:
    # ping 只是探活不是聊天事件：编成 SSE comment 帧，前端 parseSseBlock 天然忽略。
    # 唯二作用：保持连接、让客户端断开在下次写时暴露（uvicorn 只在写响应时发现断开）。
    if event["type"] == "ping":
        return ": keep-alive\n\n"
    # 事件下标编成 SSE id（重连据此续传）；`_id` 是内部字段，不进 data。
    event_id = event.get("_id")
    payload = {key: value for key, value in event.items() if key != "_id"}
    prefix = f"id: {event_id}\n" if event_id is not None else ""
    return f"{prefix}data: {json.dumps(payload, ensure_ascii=False)}\n\n"


_billing_logger = logging.getLogger("opentalos.billing")


async def _billing_loop(billing: BillingService, identity=None, governance=None, guardrail=None) -> None:
    """Periodic billing/identity/governance/guardrail maintenance (017/018/019/020)."""
    while True:
        try:
            billing.last_schedule = await asyncio.to_thread(billing.check_schedule)
            if identity is not None:
                await asyncio.to_thread(identity.check_schedule)
            if governance is not None:
                await asyncio.to_thread(governance.check_schedule)
            if guardrail is not None:
                await asyncio.to_thread(guardrail.check_schedule)
        except Exception:  # noqa: BLE001 - maintenance must not crash API
            _billing_logger.exception("billing schedule check failed")
        await asyncio.sleep(3600)


async def _sync_loop(service: SyncService) -> None:
    """Run auto-backup uploads on the configured interval (015 T059/T076)."""
    while True:
        try:
            if service.provider() != "none" and auto_backup_due(
                service, datetime.datetime.now(datetime.UTC)
            ):
                await asyncio.to_thread(
                    run_scheduled_backup,
                    service,
                    collect_backup(service.control, _DATA_ROOT),
                    notify=notifications.notify,
                )
        except Exception:  # noqa: BLE001 - background maintenance never crashes the API
            pass
        await asyncio.sleep(1800)


def create_app(
    runtime: ChatRuntime | None = None,
    model_control_store: ControlPlaneStore | None = None,
    model_discovery: ModelDiscovery | None = None,
    agent_platform_service: AgentPlatformService | None = None,
    gateway_url: str | None = None,
    privacy_store: PrivacyStore | None = None,
    gateway_access_store: GatewayAccessStore | None = None,
    subscription_store: SubscriptionStore | None = None,
    search_key_store: SearchKeyStore | None = None,
    plugin_store: PluginStore | None = None,
    media_service: MediaGenerationService | None = None,
    local_session_service: LocalSessionService | None = None,
) -> FastAPI:
    from release_platform.migrations import startup_guard

    db_override = os.environ.get("OPENTALOS_DB_PATH")
    startup_data_dir = Path(db_override).expanduser().parent if db_override else _DATA_ROOT
    startup_guard(startup_data_dir)
    resolved_gateway_url = (
        gateway_url
        or os.environ.get("OPENTALOS_GATEWAY_URL")
        or "http://127.0.0.1:3421/v1"
    )
    if runtime is None:
        runtime = ChatRuntime(
            ChatStore(_DATA_ROOT / "chat.db"),
            tavily_api_key=os.environ.get("TAVILY_API_KEY"),
            a2a_peer_url=os.environ.get("A2A_PEER_URL"),
            trace_dir=_DATA_ROOT / "traces",
            # 未设置时传 None（而不是硬编码兜底），让 ChatRuntime._get_agent() 按模型能力目录
            # 算一个默认值（未知模型回退到和改动前相同的 16000，见 model_catalog.py）。
            compaction_token_limit=(
                int(os.environ["COMPACTION_TOKEN_LIMIT"]) if os.environ.get("COMPACTION_TOKEN_LIMIT") else None
            ),
            gateway_url=resolved_gateway_url,
            gateway_token=os.environ.get("OPENTALOS_GATEWAY_LOCAL_TOKEN", "opentalos-local"),
            # 工具可靠性安全网（各工具自身超时更短，这里只是兵底）：空值回退到默认。
            tool_timeout_seconds=float(os.environ.get("TOOL_TIMEOUT_SECONDS") or 120),
            circuit_failure_threshold=int(os.environ.get("TOOL_CIRCUIT_FAILURE_THRESHOLD") or 3),
            circuit_recovery_seconds=float(os.environ.get("TOOL_CIRCUIT_RECOVERY_SECONDS") or 300),
            approval_timeout_seconds=float(os.environ.get("APPROVAL_TIMEOUT_SECONDS") or 300),
            memory_enabled=os.environ.get("MEMORY_ENABLED", "0") == "1",
            budget_tokens=int(os.environ["TASK_TOKEN_BUDGET"]) if os.environ.get("TASK_TOKEN_BUDGET") else None,
            bash_requires_approval=os.environ.get("BASH_REQUIRES_APPROVAL", "0") == "1",
            settings=AppSettingsStore(ControlPlaneStore(_DATA_ROOT / "chat.db")),
        )
    @asynccontextmanager
    async def _lifespan(app: FastAPI):
        warmup_task = None
        alert_task = None
        otlp_task = None
        quota_task = None
        session_usage_task = None
        metadata_task = None
        sync_task = None
        billing_task = None
        if os.environ.get("OPENTALOS_WARMUP_SCHEDULER", "1") == "1":
            warmup_task = asyncio.create_task(_warmup_loop(subscriptions))
        if os.environ.get("OPENTALOS_ALERT_SCHEDULER", "1") == "1":
            alert_task = asyncio.create_task(_usage_alert_loop(control_store))
        if os.environ.get("OPENTALOS_OTLP_SCHEDULER", "1") == "1":
            otlp_task = asyncio.create_task(_otlp_loop(control_store))
        if os.environ.get("OPENTALOS_QUOTA_SCHEDULER", "1") == "1":
            quota_task = asyncio.create_task(_quota_loop(control_store))
        if os.environ.get("OPENTALOS_SESSION_USAGE_SCHEDULER", "1") == "1":
            session_usage_task = asyncio.create_task(_session_usage_loop(control_store))
            metadata_task = asyncio.create_task(_session_metadata_warmup())
        if os.environ.get("OPENTALOS_SYNC_SCHEDULER", "1") == "1":
            sync_task = asyncio.create_task(_sync_loop(sync_service))
        if os.environ.get("OPENTALOS_BILLING_SCHEDULER", "1") == "1":
            billing_task = asyncio.create_task(
                _billing_loop(billing_service, identity_service, governance_service, guardrail_service)
            )
        try:
            yield
        finally:
            if warmup_task is not None:
                warmup_task.cancel()
                with contextlib.suppress(asyncio.CancelledError):
                    await warmup_task
            if alert_task is not None:
                alert_task.cancel()
                with contextlib.suppress(asyncio.CancelledError):
                    await alert_task
            if otlp_task is not None:
                otlp_task.cancel()
                with contextlib.suppress(asyncio.CancelledError):
                    await otlp_task
            if quota_task is not None:
                quota_task.cancel()
                with contextlib.suppress(asyncio.CancelledError):
                    await quota_task
            if metadata_task is not None:
                metadata_task.cancel()
                with contextlib.suppress(asyncio.CancelledError):
                    await metadata_task
            if sync_task is not None:
                sync_task.cancel()
                with contextlib.suppress(asyncio.CancelledError):
                    await sync_task
            if billing_task is not None:
                billing_task.cancel()
                with contextlib.suppress(asyncio.CancelledError):
                    await billing_task
            if session_usage_task is not None:
                session_usage_task.cancel()
                with contextlib.suppress(asyncio.CancelledError):
                    await session_usage_task
            # 进程关闭时释放 runtime 懒构造的模型客户端（httpx 连接池）。
            await app.state.runtime.aclose()

    app = FastAPI(title="OpenTalos Chat API", lifespan=_lifespan)
    app.state.runtime = runtime
    control_store = model_control_store or ControlPlaneStore(runtime.store.path)
    app.state.model_control_store = control_store
    attachment_store = TaskAttachmentStore(runtime.store.path)
    project_file_store = ProjectFileStore(runtime.store.path)
    knowledge_index = KnowledgeIndex(
        runtime.store.path,
        task_attachments=attachment_store,
        project_files=project_file_store,
        embedder=runtime.store.embed_text,
    )
    knowledge_index.sync_all()
    app.state.attachment_store = attachment_store
    app.state.project_file_store = project_file_store
    app.state.knowledge_index = knowledge_index
    runtime.bind_model_control_store(control_store)
    runtime.store.bind_model_control_store(control_store)
    app.include_router(create_settings_router(control_store))
    app.include_router(create_desktop_router(control_store))
    sync_service = SyncService(control_store)

    def _apply_backup(files: dict[str, bytes]) -> list[str]:
        save_pre_restore(_DATA_ROOT, files)
        return apply_backup(control_store, _DATA_ROOT, files)

    app.include_router(
        create_sync_router(
            sync_service,
            collect=lambda: collect_backup(control_store, _DATA_ROOT),
            apply_files=_apply_backup,
        )
    )
    session_store = SessionStore(runtime.store.path)
    session_store.recover_stale()
    runtime.bind_session_store(session_store)
    app.state.session_store = session_store
    app.include_router(create_session_router(session_store))
    app.include_router(create_capability_router(session_store))
    app.include_router(create_external_agent_router())
    if agent_platform_service is None:
        catalog = load_catalog()
        agent_platform_service = AgentPlatformService(
            AgentPlatformStore(runtime.store.path),
            control_store,
            catalog=catalog,
            discovery=AgentDiscovery(catalog),
            gateway_url=resolved_gateway_url,
        )
    app.state.agent_platform_service = agent_platform_service
    app.include_router(create_agent_platform_router(agent_platform_service))
    local_session_service = local_session_service or LocalSessionService()
    app.state.local_session_service = local_session_service
    # Pass the ledger so the list can show per-session tokens (011 FR-001).
    local_session_usage = GatewayRequestLog(runtime.store.path)
    app.state.local_session_usage = local_session_usage
    app.include_router(
        create_local_session_router(local_session_service, local_session_usage)
    )

    privacy_store = privacy_store or PrivacyStore(runtime.store.path)
    privacy_engine = PrivacyEngine(
        privacy_store,
        settings_loader=privacy_store.get_settings,
    )
    gateway_access_store = gateway_access_store or GatewayAccessStore(runtime.store.path)
    billing_service = BillingService(
        control_store.path,
        control_store=control_store,
        notifier=notifications.notify,
    )
    identity_service = IdentityService(
        control_store.path,
        billing=billing_service,
        access_store=gateway_access_store,
        notifier=notifications.notify,
    )
    from governance_platform.service import GovernanceService

    governance_service = GovernanceService(
        control_store.path, billing=billing_service, access_store=gateway_access_store,
        notifier=notifications.notify,
    )
    app.state.billing = billing_service
    app.state.identity = identity_service
    app.state.governance = governance_service
    app.include_router(
        create_model_control_router(
            control_store, model_discovery,
            billing=billing_service, access_store=gateway_access_store,
        )
    )
    app.include_router(create_billing_router(billing_service, identity=identity_service, access_store=gateway_access_store))
    app.include_router(create_identity_router(identity_service, access_store=gateway_access_store, billing=billing_service))
    app.include_router(create_governance_router(governance_service, billing=billing_service, access_store=gateway_access_store))
    subscription_store = subscription_store or SubscriptionStore(runtime.store.path)
    subscriptions = SubscriptionInventory(subscription_store)
    search_key_store = search_key_store or SearchKeyStore(runtime.store.path)
    plugin_store = plugin_store or PluginStore(_DATA_ROOT / "plugins")
    from guardrail_platform.service import GuardrailService

    guardrail_service = GuardrailService(
        control_store.path, billing=billing_service, privacy_store=privacy_store,
        privacy_engine=privacy_engine, plugin_store=plugin_store,
    )
    app.state.guardrail = guardrail_service
    app.include_router(
        create_guardrail_router(
            guardrail_service, billing=billing_service, access_store=gateway_access_store
        )
    )
    media_service = media_service or MediaGenerationService(
        MediaStore(runtime.store.path, _DATA_ROOT / "media"),
        image_backend=(
            OpenAIImageBackend(
                os.environ["OPENAI_API_KEY"],
                model=configured_image_model(AppSettingsStore(control_store).get()),
            )
            if os.environ.get("OPENAI_API_KEY")
            else None
        ),
    )
    web_fetch = WebFetchService(privacy=privacy_engine)
    deepseek_search = None
    for account in control_store.list_accounts():
        if account.get("provider") != "deepseek" or not account.get("enabled"):
            continue
        secret = control_store.get_account_secret(account["id"])
        if not secret or not secret.get("api_key"):
            continue
        try:
            deepseek_search = DeepSeekSearchClient(
                secret["api_key"],
                base_url=str(secret.get("base_url") or "https://api.deepseek.com"),
            )
        except ValueError:
            deepseek_search = None
        break
    runtime.add_extra_tools([WebFetchTool(web_fetch, search=deepseek_search)])
    if search_key_store.list_keys():
        rotating_search = RotatingTavilyClient(search_key_store)
        runtime.add_extra_tools(
            [
                WebSearchTool(rotating_search),
                WebExtractorTool(rotating_search, fallback=web_fetch),
            ]
        )
    elif deepseek_search is not None:
        runtime.add_extra_tools([WebSearchTool(deepseek_search)])
    if media_service.image_backend is not None:
        runtime.add_extra_tools([ImageGenerationTool(media_service)])
    app.state.privacy_store = privacy_store
    app.state.gateway_access_store = gateway_access_store
    app.state.subscription_store = subscription_store
    app.state.search_key_store = search_key_store
    app.state.plugin_store = plugin_store
    app.state.media_service = media_service
    app.include_router(
        create_m7_router(
            privacy_store=privacy_store,
            privacy_engine=privacy_engine,
            access_store=gateway_access_store,
            subscriptions=subscriptions,
            search_keys=search_key_store,
            plugins=plugin_store,
            media=media_service,
            web_fetch=web_fetch,
            billing=billing_service,
        )
    )
    app.include_router(create_release_router(settings_store=control_store))

    @app.middleware("http")
    async def _record_http_metrics(request, call_next):
        started = time.perf_counter()
        response = await call_next(request)
        route = request.scope.get("route")
        path = getattr(route, "path", request.url.path)
        metrics.inc(
            "opentalos_http_requests_total",
            labels={"method": request.method, "path": path, "status": str(response.status_code)},
        )
        metrics.observe(
            "opentalos_http_request_duration_seconds",
            time.perf_counter() - started,
            labels={"method": request.method, "path": path},
        )
        return response
    cors_origins = [
        origin.strip()
        for origin in os.environ.get("CORS_ORIGINS", "http://localhost:3000").split(",")
        if origin.strip()
    ]
    app.add_middleware(
        CORSMiddleware, allow_origins=cors_origins,
        allow_methods=["*"], allow_headers=["*"], allow_credentials=True,
    )
    store = runtime.store
    mcp_oauth_callbacks = PendingCallbackRegistry()

    @app.get("/health")
    async def health() -> dict:
        return {"status": "ok"}

    @app.get("/metrics")
    async def metrics_route() -> PlainTextResponse:
        # Prometheus 文本导出（无第三方依赖）。
        return PlainTextResponse(metrics.render(), media_type="text/plain; version=0.0.4")

    @app.get("/api/config")
    async def config() -> dict:
        model_name = None
        try:
            model_name = runtime.model_name
        except Exception:  # noqa: BLE001 - 配置未就绪时如实返回 null
            pass
        return {
            "model_name": model_name,
            "agent_types": ["react"],
            "skills_reachable": runtime.skills_reachable,
        }

    @app.get("/api/tasks")
    async def list_tasks(archived: int = Query(0, ge=0, le=1)) -> dict:
        # archived 用 query 而非子路径：避开与 /api/tasks/{task_id} 的路径歧义。
        # int + 范围约束 0..1：query 字符串能正常强转，非 0/1 一律 422。
        # （不用 Literal[0, 1]——pydantic v2 的字面量校验不做字符串强转，"1" 会被误判 422。）
        tasks = store.list_archived_tasks() if archived else store.list_tasks()
        return {"tasks": tasks}

    @app.post("/api/tasks", status_code=201)
    async def create_task(request: CreateTaskRequest) -> dict:
        if request.agent_id is not None and store.get_agent(request.agent_id) is None:
            raise HTTPException(404, "agent not found")
        return store.create_task("react", request.agent_id, request.max_steps)

    @app.get("/api/agents")
    async def list_agents() -> dict:
        return {"agents": store.list_agents()}

    async def _generate_spec(prompt: str):
        skills = discover_skills(_SKILLS_ROOT)
        added = load_my_skills(_MY_SKILLS_PATH, [s.name for s in skills])
        available = [(s.name, s.description) for s in skills if s.name in added]
        try:
            return await generate_agent_spec(runtime.model_client, prompt, available)
        except AgentGenerationError as exc:
            raise HTTPException(502, str(exc)) from exc

    @app.post("/api/agents/preview")
    async def preview_agent(request: GenerateAgentRequest) -> dict:
        prompt = request.prompt.strip()
        if not prompt:
            raise HTTPException(422, "prompt must not be empty")
        spec = await _generate_spec(prompt)
        return {
            "name": spec.name,
            "description": spec.description,
            "system_prompt": spec.system_prompt,
            "skills": spec.skills,
            "source_prompt": prompt,
        }

    @app.post("/api/agents", status_code=201)
    async def create_agent_route(request: AgentDraft) -> dict:
        return store.create_agent(
            name=request.name.strip(),
            description=request.description.strip(),
            system_prompt=request.system_prompt.strip(),
            skills=request.skills,
            source_prompt=request.source_prompt.strip(),
        )

    @app.patch("/api/agents/{agent_id}")
    async def update_agent_route(agent_id: str, request: AgentDraft) -> dict:
        updated = store.update_agent(
            agent_id,
            name=request.name.strip(),
            description=request.description.strip(),
            system_prompt=request.system_prompt.strip(),
            skills=request.skills,
        )
        if updated is None:
            raise HTTPException(404, "agent not found")
        return updated

    @app.post("/api/agents/generate", status_code=201)
    async def generate_agent(request: GenerateAgentRequest) -> dict:
        prompt = request.prompt.strip()
        if not prompt:
            raise HTTPException(422, "prompt must not be empty")
        spec = await _generate_spec(prompt)
        return store.create_agent(
            name=spec.name, description=spec.description, system_prompt=spec.system_prompt,
            skills=spec.skills, source_prompt=prompt,
        )

    @app.delete("/api/agents/{agent_id}", status_code=204)
    async def delete_agent(agent_id: str) -> None:
        if not store.delete_agent(agent_id):
            raise HTTPException(404, "agent not found")

    @app.get("/api/tasks/{task_id}")
    async def get_task(task_id: str) -> dict:
        task = store.get_task(task_id)
        if task is None:
            raise HTTPException(404, "task not found")
        return task

    @app.patch("/api/tasks/{task_id}")
    async def update_task(task_id: str, request: UpdateTaskRequest) -> dict:
        # 校验顺序保持 422（无有效字段）→ 400（title 空白 / 项目不存在）→ 404（任务不存在）。
        # project_id 例外：显式 null 是合法的"移出项目"操作，不算"未提供"——以 model_fields_set 为准。
        if (
            request.title is None
            and all(getattr(request, field) is None for field in _FLAG_FIELDS)
            and "project_id" not in request.model_fields_set
            and "agent_id" not in request.model_fields_set
        ):
            raise HTTPException(422, "no updatable field provided")
        # 收集式装配待更新字段：title 去首尾空白，flag 布尔统一转 SQLite 0/1。
        fields: dict[str, str | int | None] = {}
        if request.title is not None:
            title = request.title.strip()
            if not title:
                raise HTTPException(400, "title must not be blank")
            fields["title"] = title
        for field in _FLAG_FIELDS:
            value = getattr(request, field)
            if value is not None:
                fields[field] = 1 if value else 0
        if "project_id" in request.model_fields_set:
            # 项目不存在返回 400 而非 404：避免与"任务不存在"的 404 歧义
            if request.project_id is not None and store.get_project(request.project_id) is None:
                raise HTTPException(400, "project not found")
            fields["project_id"] = request.project_id  # 显式 null → 置 NULL 移出项目
        agent_changed = "agent_id" in request.model_fields_set
        if agent_changed:
            # 与创建任务同口径：未知 Agent 返回 404，不写库。显式 null → 解绑退回默认 Agent。
            if request.agent_id is not None and store.get_agent(request.agent_id) is None:
                raise HTTPException(404, "agent not found")
            fields["agent_id"] = request.agent_id
        updated = store.update_task(task_id, **fields)
        if updated is None:
            raise HTTPException(404, "task not found")
        # 换绑 Agent 后必须逐出缓存：否则下一轮仍复用按旧 system_prompt 装配好的 Agent。
        # 逐出要求当前无进行中的流——前端在 busy 时禁用了换绑入口，此处是防御性一致。
        if agent_changed:
            await runtime.evict(task_id)
        return updated

    @app.get("/api/projects")
    async def list_projects() -> dict:
        return {"projects": store.list_projects()}

    @app.post("/api/projects")
    async def create_project(request: CreateProjectRequest) -> dict:
        name = request.name.strip()
        if not name:
            raise HTTPException(400, "name must not be blank")
        return store.create_project(name)

    @app.post("/api/projects/{project_id}/files", status_code=201)
    async def upload_project_file(project_id: str, file: UploadFile = File(...)) -> dict:
        if store.get_project(project_id) is None:
            raise HTTPException(404, "project not found")
        raw = await file.read(MAX_ATTACHMENT_BYTES + 1)
        if len(raw) > MAX_ATTACHMENT_BYTES:
            raise HTTPException(413, "file too large")
        name = Path(file.filename or "file.txt").name
        if not is_supported_text_name(name):
            raise HTTPException(400, "unsupported file type; text files only")
        try:
            content = raw.decode("utf-8")
        except UnicodeDecodeError as error:
            raise HTTPException(400, "file must be UTF-8 text") from error
        try:
            created = project_file_store.add(
                project_id,
                name=name,
                mime_type=file.content_type or "text/plain",
                content=content,
                size=len(raw),
            )
        except AttachmentError as error:
            raise HTTPException(400, str(error)) from error
        await knowledge_index.index_source(
            "project_file", created["id"], name=created["name"], content=content, project_id=project_id
        )
        return created

    @app.get("/api/projects/{project_id}/files")
    async def list_project_files(project_id: str) -> dict:
        if store.get_project(project_id) is None:
            raise HTTPException(404, "project not found")
        return {"files": project_file_store.list(project_id)}

    @app.get("/api/projects/{project_id}/files/{file_id}")
    async def get_project_file(project_id: str, file_id: str) -> dict:
        if store.get_project(project_id) is None:
            raise HTTPException(404, "project not found")
        payload = project_file_store.get(project_id, file_id)
        if payload is None:
            raise HTTPException(404, "file not found")
        return payload

    @app.delete("/api/projects/{project_id}/files/{file_id}", status_code=204)
    async def delete_project_file(project_id: str, file_id: str) -> None:
        if store.get_project(project_id) is None:
            raise HTTPException(404, "project not found")
        if not project_file_store.delete(project_id, file_id):
            raise HTTPException(404, "file not found")
        knowledge_index.remove_source("project_file", file_id)

    @app.delete("/api/tasks/{task_id}", status_code=204)
    async def delete_task(task_id: str) -> None:
        if not store.delete_task(task_id):
            raise HTTPException(404, "task not found")
        knowledge_index.remove_task_sources(task_id)
        await runtime.evict(task_id)

    @app.post("/api/tasks/{task_id}/stop")
    async def stop_stream(task_id: str) -> dict:
        if store.get_task(task_id) is None:
            raise HTTPException(404, "task not found")
        # 无活动流时幂等 no-op：用户可能在流刚结束的那刻才点下"停止"。
        # 只置位信号，不等流真正退出：消费循环每轮首查信号，≤_STREAM_IDLE_S 内响应，
        # partial + stopped 标记由 stream_reply 的 finally 兜底落库。
        runtime.request_stop(task_id)
        return {"ok": True}

    @app.post("/api/tasks/{task_id}/approvals/{approval_id}")
    async def resolve_approval(task_id: str, approval_id: str, request: ApprovalDecisionBody) -> dict:
        if store.get_task(task_id) is None:
            raise HTTPException(404, "task not found")
        # 未知/已解决/不属于该任务的审批 → 404（审批是安全闸门，拒绝伪造调用）。
        if not runtime.resolve_approval(task_id, approval_id, request.approved):
            raise HTTPException(404, "unknown or already-resolved approval")
        return {"ok": True}

    @app.post("/api/tasks/{task_id}/attachments", status_code=201)
    async def upload_task_attachment(task_id: str, file: UploadFile = File(...)) -> dict:
        if store.get_task(task_id) is None:
            raise HTTPException(404, "task not found")
        raw = await file.read(MAX_ATTACHMENT_BYTES + 1)
        if len(raw) > MAX_ATTACHMENT_BYTES:
            raise HTTPException(413, "attachment too large")
        name = Path(file.filename or "attachment.txt").name
        if not is_supported_text_name(name):
            raise HTTPException(400, "unsupported attachment type; text files only")
        try:
            content = raw.decode("utf-8")
        except UnicodeDecodeError as error:
            raise HTTPException(400, "attachment must be UTF-8 text") from error
        try:
            created = attachment_store.add(
                task_id,
                name=name,
                mime_type=file.content_type or "text/plain",
                content=content,
                size=len(raw),
            )
        except AttachmentError as error:
            raise HTTPException(400, str(error)) from error
        await knowledge_index.index_source(
            "task_attachment", created["id"], name=created["name"], content=content, task_id=task_id
        )
        return created

    @app.get("/api/tasks/{task_id}/attachments")
    async def list_task_attachments(task_id: str) -> dict:
        if store.get_task(task_id) is None:
            raise HTTPException(404, "task not found")
        return {"attachments": attachment_store.list(task_id)}

    @app.get("/api/tasks/{task_id}/attachments/{attachment_id}")
    async def get_task_attachment(task_id: str, attachment_id: str) -> dict:
        if store.get_task(task_id) is None:
            raise HTTPException(404, "task not found")
        attachment = attachment_store.get(task_id, attachment_id)
        if attachment is None:
            raise HTTPException(404, "attachment not found")
        return attachment

    @app.delete("/api/tasks/{task_id}/attachments/{attachment_id}", status_code=204)
    async def delete_task_attachment(task_id: str, attachment_id: str) -> None:
        if store.get_task(task_id) is None:
            raise HTTPException(404, "task not found")
        if not attachment_store.delete(task_id, attachment_id):
            raise HTTPException(404, "attachment not found")
        knowledge_index.remove_source("task_attachment", attachment_id)

    @app.get("/api/knowledge/sources")
    async def list_knowledge_sources() -> dict:
        stats = knowledge_index.stats()
        return {"sources": knowledge_index.sources(), **stats}

    @app.post("/api/knowledge/reindex")
    async def reindex_knowledge() -> dict:
        return await knowledge_index.rebuild_async()

    @app.get("/api/knowledge/search")
    async def search_knowledge(
        q: str = Query(..., min_length=1, max_length=500),
        task_id: str | None = None,
        project_id: str | None = None,
        limit: int = Query(5, ge=1, le=20),
    ) -> dict:
        if task_id is not None and store.get_task(task_id) is None:
            raise HTTPException(404, "task not found")
        if project_id is not None and store.get_project(project_id) is None:
            raise HTTPException(404, "project not found")
        chunks, retrieval = await knowledge_index.search_async(
            q, project_id=project_id, task_id=task_id, limit=limit
        )
        return {"query": q, "chunks": chunks, "retrieval": retrieval}

    @app.get("/api/tasks/{task_id}/messages")
    async def list_messages(task_id: str) -> dict:
        if store.get_task(task_id) is None:
            raise HTTPException(404, "task not found")
        # summary 是给 runtime 恢复上下文用的内部检查点，不是聊天消息；返回给前端会渲染成
        # "未知消息类型"，也可能把整份快照暴露给 UI。只返回用户可见行。
        visible_kinds = {"user", "assistant", "tool", "stopped"}
        return {
            "messages": [
                message
                for message in store.list_messages(task_id)
                if message["kind"] in visible_kinds
            ]
        }

    @app.delete("/api/tasks/{task_id}/messages/{message_id}", status_code=204)
    async def delete_turn(task_id: str, message_id: int) -> None:
        if store.get_task(task_id) is None:
            raise HTTPException(404, "task not found")
        # 删除目标轮（user 行 + 其后直到下一 user 前的所有行）；目标非 user 行/不存在 → 404。
        if not store.delete_turn(task_id, message_id):
            raise HTTPException(404, "user message not found")
        # 缓存 agent 的 transcript 仍含被删内容，逐出强制下轮从 DB 重放。
        await runtime.evict(task_id)

    @app.post("/api/tasks/{task_id}/messages")
    async def post_message(task_id: str, request: PostMessageRequest) -> StreamingResponse:
        if store.get_task(task_id) is None:
            raise HTTPException(404, "task not found")

        async def event_stream():
            async for event in runtime.stream_reply(task_id, request.content):
                yield _sse(event)

        return StreamingResponse(event_stream(), media_type="text/event-stream")

    @app.get("/api/tasks/{task_id}/stream")
    async def resume_stream(task_id: str, after: int = Query(0, ge=0)) -> StreamingResponse:
        # 续传：断连/刷新后按 after 补齐错过的 SSE 事件并跟随到本轮结束。
        # 运行已结束/不存在时返回空流（前端据此改为刷新历史）。
        if store.get_task(task_id) is None:
            raise HTTPException(404, "task not found")

        async def event_stream():
            async for event in runtime.stream_reply(task_id, None, after=after):
                yield _sse(event)

        return StreamingResponse(event_stream(), media_type="text/event-stream")

    @app.post("/api/tasks/{task_id}/steer")
    async def steer_turn(task_id: str, request: PostMessageRequest) -> dict:
        if store.get_task(task_id) is None:
            raise HTTPException(404, "task not found")
        # 无进行中的运行时 409：前端据此改走普通发送（新起一轮）。
        if not await runtime.steer(task_id, request.content):
            raise HTTPException(409, "no active turn to steer")
        return {"ok": True}

    @app.get("/api/skills")
    async def list_skills() -> dict:
        skills = discover_skills(_SKILLS_ROOT)
        all_names = [s.name for s in skills]
        added = load_my_skills(_MY_SKILLS_PATH, all_names)
        tags = load_tags(_SKILL_TAGS_PATH)
        usage = load_usage(_SKILL_USAGE_PATH)
        return {
            "reachable": True,
            "skills": [
                {
                    "name": s.name,
                    "description": s.description,
                    "added": s.name in added,
                    "tags": tags.get(s.name, []),
                    "usage_count": usage.get(s.name, 0),
                }
                for s in skills
            ],
        }

    @app.post("/api/skills/github/scan")
    async def scan_github_skills(request: GithubScanBody) -> dict:
        try:
            validate_repo_url(request.repo_url)
        except GithubImportError as error:
            raise HTTPException(400, str(error))
        try:
            candidates = await scan_github_repo(request.repo_url)
        except GithubImportError as error:
            raise HTTPException(502, str(error))
        return {"candidates": [c.model_dump() for c in candidates]}

    @app.post("/api/skills/github/import")
    async def import_github_skills_route(request: GithubImportBody) -> dict:
        try:
            validate_repo_url(request.repo_url)
        except GithubImportError as error:
            raise HTTPException(400, str(error))
        try:
            imported, skipped = await import_github_skills(
                request.repo_url, request.relative_paths, _SKILLS_ROOT
            )
        except GithubImportError as error:
            raise HTTPException(502, str(error))
        return {"imported": imported, "skipped": [s.model_dump() for s in skipped]}

    @app.post("/api/my-skills/{name}")
    async def add_my_skill_route(name: str) -> dict:
        all_names = [s.name for s in discover_skills(_SKILLS_ROOT)]
        if not add_my_skill(_MY_SKILLS_PATH, all_names, name):
            raise HTTPException(404, f'Unknown skill "{name}".')
        return {"added": True}

    @app.delete("/api/my-skills/{name}")
    async def remove_my_skill_route(name: str) -> dict:
        all_names = [s.name for s in discover_skills(_SKILLS_ROOT)]
        remove_my_skill(_MY_SKILLS_PATH, all_names, name)
        return {"added": False}

    @app.post("/api/skill-upload")
    async def upload_skill_route(file: UploadFile) -> dict:
        # 只读取上限 +1 字节；超出即交给 extractor 报错，避免把任意大的上传整个读进内存。
        content = await file.read(MAX_UPLOAD_BYTES + 1)
        try:
            name = extract_uploaded_skill(content, _SKILLS_ROOT)
        except SkillUploadError as error:
            raise HTTPException(422, str(error))
        return {"name": name}

    @app.get("/api/skills/{name}")
    async def get_skill_detail_route(name: str) -> dict:
        skill = next((s for s in discover_skills(_SKILLS_ROOT) if s.name == name), None)
        if skill is None:
            raise HTTPException(404, f'Unknown skill "{name}".')
        all_names = [s.name for s in discover_skills(_SKILLS_ROOT)]
        added = load_my_skills(_MY_SKILLS_PATH, all_names)
        tags = load_tags(_SKILL_TAGS_PATH)
        usage = load_usage(_SKILL_USAGE_PATH)
        # SKILL.md 的正文预览剥掉 frontmatter（裸 YAML 喂 Markdown 渲染器会很难看），
        # 原始 YAML 文本单独留一份给"技能详情"展示。
        files = []
        for relative_path, raw_content in list_skill_files(skill.dir):
            if relative_path == "SKILL.md":
                _, body = parse_frontmatter(skill.content)
                files.append({"path": relative_path, "content": body})
            else:
                entry = {"path": relative_path, "content": raw_content}
                if raw_content is None:
                    try:
                        entry["content_b64"] = base64.b64encode(
                            (skill.dir / relative_path).read_bytes()
                        ).decode("ascii")
                    except OSError:
                        entry["content_b64"] = None
                files.append(entry)
        return {
            "name": skill.name,
            "description": skill.description,
            "frontmatter_yaml": extract_frontmatter_text(skill.content),
            "tags": tags.get(skill.name, []),
            "usage_count": usage.get(skill.name, 0),
            "added": skill.name in added,
            "updated_at": skill.updated_at,
            "files": files,
            "directories": list_skill_directories(skill.dir),
        }

    @app.post("/api/skills/{name}/usage-examples")
    async def suggest_skill_usage_route(name: str, request: SkillUsageExamplesBody) -> dict:
        items = await runtime.suggest_skill_usage(name, request.description)
        return {"items": items}

    @app.post("/api/mcp/servers")
    async def create_mcp_server_route(request: CreateMCPServerBody) -> dict:
        name = request.name.strip()
        if not name:
            raise HTTPException(400, "name must not be blank")
        try:
            server_config = validate_server_config(
                {
                    "transport": request.transport,
                    "command": request.command,
                    "args": request.args,
                    "url": request.url,
                    "env": request.env,
                }
            )
        except MCPConfigValidationError as error:
            raise HTTPException(422, str(error)) from error
        try:
            async with MCPClient(server_config) as client:
                tools = await client.list_tools()
        except MCPConnectionError as error:
            raise HTTPException(502, str(error)) from error
        config = (
            {"command": request.command, "args": request.args, **({"env": request.env} if request.env else {})}
            if request.transport == "stdio"
            else {"url": request.url}
        )
        cached_tools = [
            {"name": t.name, "description": t.description, "input_schema": t.input_schema} for t in tools
        ]
        return store.create_mcp_server(
            name=name, transport=request.transport, config=config, cached_tools=cached_tools
        )

    @app.get("/api/mcp/servers")
    async def list_mcp_servers_route() -> dict:
        return {"servers": store.list_mcp_servers()}

    @app.patch("/api/mcp/servers/{server_id}")
    async def update_mcp_server_route(server_id: str, request: UpdateMCPServerBody) -> dict:
        updated = store.set_mcp_server_enabled(server_id, request.enabled)
        if updated is None:
            raise HTTPException(404, "server not found")
        return updated

    @app.post("/api/mcp/servers/{server_id}/refresh")
    async def refresh_mcp_server_route(server_id: str) -> dict:
        existing = store.get_mcp_server(server_id)
        if existing is None:
            raise HTTPException(404, "server not found")
        try:
            server_config = validate_server_config(
                {"transport": existing["transport"], **existing["config"]}
            )
        except MCPConfigValidationError as error:
            return store.update_mcp_server_probe_result(server_id, last_error=str(error))
        try:
            async with MCPClient(server_config) as client:
                tools = await client.list_tools()
        except MCPConnectionError as error:
            return store.update_mcp_server_probe_result(server_id, last_error=str(error))
        cached_tools = [
            {"name": t.name, "description": t.description, "input_schema": t.input_schema} for t in tools
        ]
        return store.update_mcp_server_probe_result(server_id, last_error=None, cached_tools=cached_tools)

    @app.delete("/api/mcp/servers/{server_id}", status_code=204)
    async def delete_mcp_server_route(server_id: str) -> None:
        if not store.delete_mcp_server(server_id):
            raise HTTPException(404, "server not found")

    @app.post("/api/providers")
    async def create_provider_config_route(request: CreateProviderConfigBody) -> dict:
        try:
            return store.create_provider_config(
                name=request.name, purpose=request.purpose, backend=request.backend,
                base_url=request.base_url, api_key=request.api_key, model_name=request.model_name,
            )
        except ValueError as error:
            raise HTTPException(400, str(error)) from error

    @app.get("/api/providers")
    async def list_provider_configs_route(purpose: str | None = None) -> dict:
        return {"providers": store.list_provider_configs(purpose=purpose)}

    @app.patch("/api/providers/{config_id}")
    async def update_provider_config_route(config_id: str, request: UpdateProviderConfigBody) -> dict:
        updated = store.update_provider_config(
            config_id, name=request.name, base_url=request.base_url,
            api_key=request.api_key, model_name=request.model_name,
        )
        if updated is None:
            raise HTTPException(404, "provider config not found")
        if request.active is True:
            updated = store.set_provider_config_active(config_id)
        elif request.active is False:
            updated = store.set_provider_config_inactive(config_id)
        return updated

    @app.delete("/api/providers/{config_id}", status_code=204)
    async def delete_provider_config_route(config_id: str) -> None:
        if not store.delete_provider_config(config_id):
            raise HTTPException(404, "provider config not found")

    @app.get("/api/mcp/oauth/callback")
    async def mcp_oauth_callback_route(oauth_request: Request, state: str) -> dict:
        # 浏览器完成 OAuth 授权后重定向到这里；只负责解析挂起的 Future，不自己监听独立端口
        # （见 specs/003-pi-mcp-client-alignment/research.md Decision 6）。本仓库目前没有任
        # 何配置场景需要 OAuth（FR-011 收尾半句），这条路由先就位，等第一个真实 OAuth 服务器
        # 接入时才会有东西真正调用 register()。
        params = dict(oauth_request.query_params)
        if not mcp_oauth_callbacks.resolve(state, params):
            raise HTTPException(404, "unknown or already-resolved OAuth callback state")
        return {"ok": True}

    @app.get("/api/memories")
    async def list_memories_route() -> dict:
        memories = [
            {k: v for k, v in m.items() if k != "embedding"} for m in store.semantic.list_memories()
        ]
        return {"memories": memories}

    @app.post("/api/memories", status_code=201)
    async def create_memory_route(request: CreateMemoryBody) -> dict:
        content = request.content.strip()
        if not content:
            raise HTTPException(400, "memory content is required")
        importance = min(1.0, max(0.0, request.importance))
        memory = await asyncio.to_thread(
            store.semantic.remember_manual,
            content,
            importance,
        )
        return {key: value for key, value in memory.items() if key != "embedding"}

    @app.delete("/api/memories/{memory_id}", status_code=204)
    async def delete_memory_route(memory_id: int) -> None:
        if not store.semantic.delete_memory(memory_id):
            raise HTTPException(404, "memory not found")

    @app.post("/api/memories/forget")
    async def forget_memories_route(request: ForgetMemoriesBody) -> dict:
        try:
            deleted = store.semantic.forget(
                request.strategy,
                threshold=request.threshold,
                max_age_days=request.max_age_days,
                max_count=request.max_count,
            )
        except ValueError as error:
            raise HTTPException(400, str(error)) from error
        return {"deleted": deleted}

    @app.post("/api/memories/consolidate")
    async def consolidate_memories_route(request: ConsolidateMemoriesBody) -> dict:
        merged = await runtime.consolidate_memories(request.similarity_threshold)
        return {"merged": merged}

    @app.get("/api/runs")
    async def list_runs_route(limit: int = Query(50, ge=1, le=200)) -> dict:
        runs = list_run_summaries(runtime.trace_dir, limit=limit) if runtime.trace_dir else []
        enriched = []
        for run in runs:
            task_title = None
            if run["task_id"]:
                task = store.get_task(run["task_id"])
                task_title = task["title"] if task else None
            enriched.append({**run, "task_title": task_title})
        return {"runs": enriched}

    @app.delete("/api/runs/{session_id}", status_code=204)
    async def delete_run_route(session_id: str) -> None:
        if not _SESSION_ID_PATTERN.fullmatch(session_id):
            raise HTTPException(404, "run not found")
        if runtime.trace_dir is None:
            raise HTTPException(404, "run not found")
        paths = (
            runtime.trace_dir / f"{session_id}.jsonl",
            runtime.trace_dir / f"{session_id}.html",
        )
        existing = [path for path in paths if path.is_file()]
        if not existing:
            raise HTTPException(404, "run not found")
        for path in existing:
            await asyncio.to_thread(path.unlink)

    @app.get("/api/runs/{session_id}/report")
    async def get_run_report_route(session_id: str) -> HTMLResponse:
        if not _SESSION_ID_PATTERN.fullmatch(session_id):
            raise HTTPException(404, "run not found")
        if runtime.trace_dir is None:
            raise HTTPException(404, "run not found")
        report_path = runtime.trace_dir / f"{session_id}.html"
        if not report_path.is_file():
            raise HTTPException(404, "run not found")
        return HTMLResponse(report_path.read_text(encoding="utf-8"))

    return app


app = create_app()
