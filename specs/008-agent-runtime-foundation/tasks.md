# Tasks: Agent Runtime Foundation

**Input**: Design documents from `/specs/008-agent-runtime-foundation/`

**Prerequisites**: plan.md, spec.md, research.md, data-model.md, contracts/

**Tests**: 本规格遵循项目宪法 TDD，所有业务逻辑任务前必须有失败测试。

**Organization**: 按用户故事组织；US1/US2/US3 为 P1，US4/US5 为 P2。

## Format: `[ID] [P?] [Story] Description`

- **[P]**: 可并行（不同文件、无未完成依赖）
- **[Story]**: 所属用户故事
- 所有任务包含精确文件路径

## Phase 1: Setup (Shared Infrastructure)

**Purpose**: 建立共享存储与运行时包骨架

- [x] T001 创建统一 SQLite 连接层的失败测试，覆盖 WAL、busy_timeout、foreign_keys，文件 `tests/storage/test_sqlite.py`
- [x] T002 实现统一连接层，文件 `packages/storage/sqlite.py`
- [x] T003 [P] 创建 `packages/agent_runtime/__init__.py` 与包导出
- [x] T004 [P] 为 Session schema 迁移写失败测试，文件 `tests/agent_runtime/test_schema.py`
- [x] T005 实现 Session/Event/Usage/Policy/AgentRun schema 与迁移，文件 `packages/agent_runtime/schema.py`
- [x] T006 将现有 `apps/api/db.py` 接入统一连接层，文件 `apps/api/db.py`
- [x] T007 将 `packages/gateway/request_log.py` 接入统一连接层，文件 `packages/gateway/request_log.py`
- [x] T008 将 `packages/model_platform/control_plane.py` 接入统一连接层，文件 `packages/model_platform/control_plane.py`

---

## Phase 2: Foundational (Blocking Prerequisites)

**Purpose**: 事件、状态机、API 骨架；阻塞所有用户故事

- [x] T009 为事件追加、单调 sequence、重复事件拒绝写失败测试，文件 `tests/agent_runtime/test_events.py`
- [x] T010 实现事件类型、追加与游标查询，文件 `packages/agent_runtime/events.py`
- [x] T011 为 Session 状态机合法/非法迁移写失败测试，文件 `tests/agent_runtime/test_sessions.py`
- [x] T012 实现 Session/Turn/AgentRun 创建与状态迁移投影，文件 `packages/agent_runtime/sessions.py`
- [x] T013 为 Session API 契约写失败测试，文件 `tests/apps/api/test_session_routes.py`
- [x] T014 实现 Session 路由骨架（GET/列表/事件回放/取消），文件 `apps/api/session_routes.py`
- [x] T015 在 `apps/api/main.py` 注册 Session 路由
- [x] T016 为 SSE 事件流写失败测试，文件 `tests/apps/api/test_session_events.py`
- [x] T017 实现 SSE 流、心跳、断线游标与终态关闭，文件 `apps/api/session_routes.py`
- [x] T018 为崩溃恢复写失败测试，文件 `tests/agent_runtime/test_recovery.py`
- [x] T019 实现启动时遗留 running Session 的恢复/失败标记，文件 `packages/agent_runtime/sessions.py`

**Checkpoint**: Session 基础能力可用，US1 可以开始。

---

## Phase 3: User Story 1 - 实时查看 Session 运行状态 (Priority: P1) 🎯 MVP

**Goal**: 用户能看到 Session 当前状态、轮次、工具和审批状态。

**Independent Test**: 新建任务，观察状态从 idle→running→tool_running→completed；刷新/重连恢复；取消后进入 cancelled。

### Tests for User Story 1

- [ ] T020 [P] [US1] 为状态投影和事件顺序写集成测试，文件 `tests/agent_runtime/test_session_projection.py`
- [ ] T021 [P] [US1] 为 Session 路由错误码/校验写契约测试，文件 `tests/apps/api/test_session_routes.py`
- [ ] T022 [P] [US1] 为 Session 监控组件写 Vitest 测试，文件 `apps/web/components/sessions/SessionMonitor.test.tsx`

### Implementation for User Story 1

- [ ] T023 [US1] 实现 Session 状态投影查询与事件 payload 序列化，文件 `packages/agent_runtime/sessions.py`
- [ ] T024 [US1] 在 API 中暴露 GET Session、事件回放、列表、取消，文件 `apps/api/session_routes.py`
- [ ] T025 [US1] 实现前端 Session API 与 SSE 客户端，文件 `apps/web/lib/session-api.ts`
- [ ] T026 [US1] 实现 SessionMonitor 状态/时间线/审批/错误 UI，文件 `apps/web/components/sessions/SessionMonitor.tsx`
- [ ] T027 [US1] 在任务页接入 SessionMonitor，文件 `apps/web/app/t/[id]/page.tsx`
- [ ] T028 [US1] 在任务执行入口创建 Session/Turn 并写入 started 事件，文件 `apps/api/main.py`
- [ ] T029 [US1] 在工具执行入口写入 tool.started/tool.finished 事件，文件 `packages/tool/`（按现有工具执行层定位）

**Checkpoint**: US1 可独立演示和测试。

---

## Phase 4: User Story 2 - 按 Session 统计 Token 与成本 (Priority: P1)

**Goal**: Session 汇总 Token/成本，与 Gateway 明细一致。

**Independent Test**: 执行含多次请求的 Session，Session 用量等于 `billable=1` 请求之和；刷新/重启后保留。

### Tests for User Story 2

- [ ] T030 [P] [US2] 为 Session 用量聚合与幂等写失败测试，文件 `tests/agent_runtime/test_usage.py`
- [ ] T031 [P] [US2] 为 Gateway 重试/计费标记写失败测试，文件 `tests/gateway/test_request_correlation.py`
- [ ] T032 [P] [US2] 为 Session usage API 写契约测试，文件 `tests/apps/api/test_session_usage.py`

### Implementation for User Story 2

- [ ] T033 [US2] 实现用量记录与 SessionUsage 投影，文件 `packages/agent_runtime/usage.py`
- [ ] T034 [US2] 扩展 `gateway_requests` 关联/attempt/billable 字段，文件 `packages/gateway/request_log.py`
- [ ] T035 [US2] Gateway complete/stream 完成后写入关联与用量事件，文件 `packages/gateway/service.py`
- [ ] T036 [US2] 实现 `/api/sessions/{id}/usage`，文件 `apps/api/session_routes.py`
- [ ] T037 [US2] 前端 SessionMonitor 展示 Token/成本与 Provider 拆分，文件 `apps/web/components/sessions/SessionMonitor.tsx`

**Checkpoint**: US1 + US2 可用，形成 MVP 账本。

---

## Phase 5: User Story 3 - 能力开关不可绕过 (Priority: P1)

**Goal**: 能力清单、Session 策略、执行前拦截和审计。

**Independent Test**: 关闭 shell/file_write 后模型请求被拒绝且无副作用；打开后可执行。

### Tests for User Story 3

- [ ] T038 [P] [US3] 为能力清单/策略校验写失败测试，文件 `tests/agent_runtime/test_capabilities.py`
- [ ] T039 [P] [US3] 为能力 API 契约写失败测试，文件 `tests/apps/api/test_capability_routes.py`
- [ ] T040 [P] [US3] 为间接调用/子 Agent 绕过写失败测试，文件 `tests/agent_runtime/test_capability_gate.py`

### Implementation for User Story 3

- [ ] T041 [US3] 实现 CapabilityDefinition 清单与默认策略，文件 `packages/agent_runtime/capabilities.py`
- [ ] T042 [US3] 实现 SessionCapabilityPolicy 持久化与校验，文件 `packages/agent_runtime/capabilities.py`
- [ ] T043 [US3] 实现 CapabilityGate 与 denied/approval 审计事件，文件 `packages/agent_runtime/capabilities.py`
- [ ] T044 [US3] 在统一工具执行入口接入 CapabilityGate，文件 `packages/tool/`（按现有执行层定位）
- [ ] T045 [US3] 实现 `/api/capabilities` 与 `/api/sessions/{id}/capabilities`，文件 `apps/api/capability_routes.py`
- [ ] T046 [US3] 前端能力面板与开关，文件 `apps/web/components/sessions/CapabilityPanel.tsx`

**Checkpoint**: P1 能力完成。

---

## Phase 6: User Story 4 - Gateway 与 Agent 步骤关联 (Priority: P2)

**Goal**: 请求可追到 Session/Turn/AgentRun，区分重试与计费。

**Independent Test**: 一次 Session 的模型请求带有相同 session_id；重试可区分；Session 成本下钻只显示关联请求。

### Tests for User Story 4

- [ ] T047 [P] [US4] 为内部请求头解析/透传写失败测试，文件 `tests/gateway/test_correlation_headers.py`
- [ ] T048 [P] [US4] 为未携带 Session 的外部请求写失败测试，文件 `tests/gateway/test_standalone_requests.py`

### Implementation for User Story 4

- [ ] T049 [US4] Gateway 读取并校验关联请求头，文件 `apps/gateway/main.py`
- [ ] T050 [US4] OpenAI/Anthropic 内部客户端传递关联头，文件 `packages/ai/`（按现有客户端定位）
- [ ] T051 [US4] 关联字段写入请求账本与 CSV/汇总，文件 `packages/gateway/request_log.py`
- [ ] T052 [US4] 前端请求明细增加 Session 跳转，文件 `apps/web/app/usage/page.tsx`

**Checkpoint**: 关联链路可用。

---

## Phase 7: User Story 5 - 外部 Agent 运行记录 (Priority: P2)

**Goal**: 外部 Agent 以 AgentRun/事件形式进入同一监控模型（不实现完整 Supervisor）。

**Independent Test**: 通过内部接口创建 external AgentRun，写入 stdout/exit 事件，状态收敛；缺失可执行文件时返回错误。

### Tests for User Story 5

- [ ] T053 [P] [US5] 为外部 AgentRun 创建/状态收敛写失败测试，文件 `tests/agent_runtime/test_external_runs.py`
- [ ] T054 [P] [US5] 为外部运行事件 API 写契约测试，文件 `tests/apps/api/test_external_run_routes.py`

### Implementation for User Story 5

- [ ] T055 [US5] 实现 AgentRun kind/exit_code/metadata 与状态迁移，文件 `packages/agent_runtime/sessions.py`
- [ ] T056 [US5] 实现内部 external run 创建/事件写入 API，文件 `apps/api/session_routes.py`
- [ ] T057 [US5] 前端时间线显示 external.stdout/stderr/exited，文件 `apps/web/components/sessions/SessionMonitor.tsx`

**Checkpoint**: 外部 Agent 可接入同一监控模型。

---

## Phase 8: Polish & Cross-Cutting Concerns

- [ ] T058 [P] 增加 Session 事件 30 天清理任务与测试，文件 `packages/agent_runtime/retention.py`
- [ ] T059 [P] 增加并发写入负载脚本，文件 `scripts/check_session_write_load.py`
- [ ] T060 [P] 更新 API 文档与 quickstart 验证记录，文件 `specs/008-agent-runtime-foundation/quickstart.md`
- [ ] T061 运行全量 pytest、Vitest、tsc、eslint
- [ ] T062 构建安装版并执行真实 Session 烟测
- [ ] T063 更新 `specs/007-magpie-python-parity` 相关能力证据（如适用）

---

## Dependencies & Execution Order

### Phase Dependencies

- Setup (Phase 1) 无依赖，可立即开始。
- Foundational (Phase 2) 依赖 Setup，阻塞所有用户故事。
- US1/US2/US3 (P1) 可在 Foundational 后并行；建议按 US1→US2→US3 顺序交付。
- US4/US5 (P2) 依赖 US1/US2 的事件与关联模型。
- Polish 依赖目标用户故事完成。

### User Story Dependencies

- US1：依赖 T009–T019。
- US2：依赖 US1 的 Session/Turn 模型与 T033/T034。
- US3：依赖 T010 事件与 T012 状态机。
- US4：依赖 US2 的 gateway 关联字段。
- US5：依赖 US1 的 Session/AgentRun 模型。

### Parallel Opportunities

- T003/T004/T006/T007/T008 可并行。
- T020/T021/T022 可并行。
- T030/T031/T032 可并行。
- T038/T039/T040 可并行。
- T047/T048 可并行。
- T053/T054 可并行。

## Implementation Strategy

### MVP First

1. Phase 1 + Phase 2。
2. US1（Session 状态与实时事件）。
3. US2（Token/成本）。
4. US3（能力开关）。
5. 停止并执行 quickstart 验证。

### Incremental Delivery

- 每个 P1 故事完成后都能独立演示。
- US4/US5 在 P1 稳定后接入。
- 外部 Agent Supervisor 的进程/PTY 实现留给后续规格，不在本任务中扩展。
