# Implementation Plan: Agent Runtime Foundation

**Branch**: `008-agent-runtime-foundation` | **Date**: 2026-12-05 | **Spec**: [spec.md](./spec.md)

**Input**: Feature specification from `/specs/008-agent-runtime-foundation/spec.md`

## Summary

为 OpenTalos 增加统一的 Agent 运行账本：以 Session 为中心记录状态、事件、能力策略、Token 与成本，并把 Gateway 请求、内置 Agent、后续外部 Agent 运行关联到同一条时间线。技术路线保持现有 Python/FastAPI + Next.js/React + SQLite，不整体换栈；先解决 SQLite 多进程写入、Session 事件模型、能力执行前拦截和 Gateway 关联。

## Technical Context

**Language/Version**: Python 3.12+、TypeScript 5、React 19、Next.js 16

**Primary Dependencies**: FastAPI、Uvicorn、Pydantic v2、httpx、SQLite `sqlite3`、Next.js、Vitest、pytest

**Storage**: SQLite（WAL + busy_timeout），现有 `chat.db`/`control.db` 数据文件；不引入 PostgreSQL/Redis

**Testing**: pytest、pytest-asyncio、Vitest、React Testing Library

**Target Platform**: 桌面端优先（当前 macOS x86_64），代码保持跨平台；Windows PTY 由后续外部 Agent Supervisor 规格处理

**Project Type**: 桌面应用 + 本地多服务后端 + Web UI

**Performance Goals**: Session 状态 1 秒内可见；事件更新 500ms 内推送；10 个并发 Session 连续 30 分钟无 SQLite 写锁失败；Gateway 关联开销 p95 < 5ms

**Constraints**: 单用户桌面、本地回环服务、事件历史默认保留 30 天、旧数据必须可迁移、不能破坏现有 OpenAI/Anthropic 兼容协议

**Scale/Scope**: 单机 10 个并发 Session；单 Session 数千条事件；请求账本百万级行以内

## Constitution Check

*GATE: Must pass before Phase 0 research. Re-check after Phase 1 design.*

- **I. TDD**：每个新增业务能力先写失败测试，再实现；数据库迁移、Session 状态机、能力拦截、Gateway 关联都必须有单元/集成测试。
- **II. 代码规范**：Python 遵循现有格式，TypeScript 通过 ESLint、`tsc --noEmit`、Vitest。
- **III. 输入校验**：所有新 HTTP 接口使用 Pydantic 请求/响应模型；Session ID、能力名、事件游标、时间范围必须校验。
- **IV. YAGNI**：本期只实现 Session 事件账本、Token/成本、能力策略、Gateway 关联；外部 Agent Supervisor 仅定义运行模型，不实现完整 PTY/进程管理。
- **V. 接口文档**：所有新增路由在 `contracts/` 中记录请求、响应、错误码，并随实现同步。

**Gate Result**: PASS。无违宪项；新增复杂度用于解决已确认的多进程账本与 Session 可观测性需求。

## Project Structure

### Documentation (this feature)

```text
specs/008-agent-runtime-foundation/
├── plan.md
├── research.md
├── data-model.md
├── quickstart.md
├── contracts/
│   ├── session-api.md
│   ├── capability-api.md
│   └── gateway-correlation.md
└── tasks.md
```

### Source Code (repository root)

```text
apps/api/
├── db.py                         # 现有 ChatStore；接入统一 SQLite 连接
├── main.py                       # 注册 session/capability 路由、SSE
├── session_routes.py             # 新增 Session API/SSE
└── capability_routes.py          # 新增能力清单与策略 API

apps/web/
├── app/t/[id]/page.tsx           # 任务页接入 Session 监控
├── components/sessions/          # Session 状态、事件、用量面板
└── lib/session-api.ts            # Session API 客户端与 SSE

packages/storage/
└── sqlite.py                     # WAL、busy_timeout、连接工厂、迁移辅助

packages/agent_runtime/
├── __init__.py
├── events.py                     # 事件类型、追加、游标
├── sessions.py                   # Session/Turn/AgentRun 状态机
├── usage.py                      # Token/成本聚合
└── capabilities.py               # 能力清单、策略、执行前拦截

packages/gateway/
├── request_log.py                # 增加关联字段、幂等/计费标记
├── service.py                    # 从内部请求头传递关联 ID
└── resolver.py                   # 保持现有模型解析

tests/
├── agent_runtime/                # 事件、状态机、能力、用量
├── apps/api/                     # Session/Capability 路由测试
├── gateway/                      # 关联字段、重试计费测试
└── web 对应 apps/web 下 Vitest
```

**Structure Decision**: 保持现有 monorepo。新增 `packages/storage` 与 `packages/agent_runtime`，避免把账本逻辑塞进 `apps/api/main.py`；前端新增 `components/sessions`，不改 DeepResearch、AgentRL、Agent 评估的独立工作台结构。

## Complexity Tracking

| Violation | Why Needed | Simpler Alternative Rejected Because |
|---|---|---|
| 新增 `packages/agent_runtime` | Session 事件、能力策略、用量聚合是跨 API/Gateway/未来 Supervisor 的共享契约 | 放进 `apps/api` 会让 Gateway 和外部 Agent 依赖 API 进程内部模块 |
| 新增 `packages/storage` | 多进程必须统一 WAL、busy_timeout、迁移入口 | 每个模块各自 `sqlite3.connect()` 无法保证一致配置 |
| 事件表 + 投影表 | 需要可回放时间线和快速读取当前状态 | 只存当前状态无法恢复历史、无法做断线重放 |
