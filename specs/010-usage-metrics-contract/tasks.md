---

description: "Task list for 用量指标契约与回归防护"
---

# Tasks: 用量指标契约与回归防护

**Input**: Design documents from `specs/010-usage-metrics-contract/`

**Prerequisites**: plan.md（技术栈与结构）、spec.md（5 个用户故事）、research.md（R1–R10）、
data-model.md（派生字段与缓存 v2）、contracts/（usage-api、session-metadata-cache）、quickstart.md

**Tests**: 必要 — 项目宪法 I 规定 TDD 不可协商，所有业务代码先有失败测试。每个用户故事的测试任务必须
先于其实现任务完成（RED → GREEN → REFACTOR）。

**Organization**: 任务按用户故事分组，每个故事可独立实现、独立验证、独立交付。

## Format: `[ID] [P?] [Story] Description`

- **[P]**: 可并行（不同文件、无未完成依赖）
- **[Story]**: 所属用户故事（US1–US5）
- 每条任务都带精确文件路径

## Path Conventions

仓库为多包 monorepo：后端能力在 `packages/*`，HTTP 边界在 `apps/api`，前端在 `apps/web`，测试在
`tests/*` 与 `apps/web/**/*.test.ts`。

---

## Phase 1: Setup（共享基础设施）

**Purpose**: 建立可复用的测试夹具，避免每个故事重复造账本数据。

- [x] T001 [P] 新增账本测试工厂 `tests/gateway/ledger_factory.py`：一行=固定样例（input 100 / output 50 / cached 1000 / cache_write 20），支持指定 `created_at`、`status`、`parent_request_id`、`attempt`、`billable`、`cost_usd`、`model_resolved`、`client_name`，供账本层与 API 层复用
- [x] T002 [P] 扩展 `tests/apps/api/conftest.py`：提供注入 `GatewayRequestLog`（临时库）+ `ControlPlaneStore`（可写 `day_start`、价格、币种）的 `usage_api` 夹具
- [x] T003 在 `apps/web/lib/usage-range.test.ts` 建空测试文件并接入现有 Vitest 配置，确认 `pnpm test` 能发现新套件（必须先于 T038；同文件串行；**基础设施任务，不映射 FR/SC**）

**Checkpoint**: 夹具就绪，任何故事都能独立起跑。

---

## Phase 2: Foundational（阻塞性前置）

**Purpose**: 三个故事共同依赖的底层契约：唯一过滤构建器、唯一 token 合计、会话元数据缓存隔离。

**⚠️ CRITICAL**: 未完成前不要开始任何用户故事的实现任务（测试任务可先写）。

- [x] T004 [P] 在 `tests/gateway/test_request_log.py` 增加 `FilterSpec` 契约测试：同一组筛选条件生成的 SQL 片段与 values 必须被 `usage_report` / `query_requests` / `export_csv` / `usage_summary` / 热力图共用（断言"任一面漏条件即失败"），字段语义见 `data-model.md` → `gateway_requests.parent_request_id`、`gateway_requests.billable`
- [x] T005 在 `packages/gateway/request_log.py` 实现 `FilterSpec`（6 字段 + `where()`）与模块级 `token_total()`，并把 `usage_report`、`query_requests`、`export_csv`、`usage_summary`、`heat_rows` 的 WHERE 与合计表达式改为引用它们（引用 `data-model.md` → 派生值 `total_tokens`）
- [x] T006 [P] 在 `tests/agent_platform/test_local_sessions.py` 增加缓存隔离测试：`home A` 写入后 `home B` 读取必须为 `None`；v1 裸数组视为未命中；`scanned_at` 超 24h 视为未命中（引用 `data-model.md` → 会话元数据快照 `version`、`home`、`scanned_at`）
- [x] T007 在 `packages/agent_platform/session_metadata.py` 参数化 `scan_session_metadata(home, cache_path)` / `cached_session_metadata(cache_path)`，改为 `{version, home, scanned_at, sessions}` 结构并原子写（`os.replace`），移除跨 home 的模块级单例复用（契约：`contracts/session-metadata-cache.md`；约束引用 `data-model.md` → 会话元数据快照 `version`、`home`、`scanned_at`）
- [x] T008 [P] 在 `apps/api/main.py` 与 `packages/agent_platform/sessions.py` 注入 `cache_path`（`user_data_dir()/cache/session-metadata.json`），保持 `LocalSessionService` 构造参数向后兼容
- [x] T009 运行 `.venv/bin/pytest -q tests/apps/api/test_local_session_routes.py tests/agent_platform/test_local_sessions.py`，确认审计 D7 的对应用例由红转绿

**Checkpoint**: 账本与缓存的"唯一真相源"就位。

---

## Phase 3: User Story 1 - 同一个 Token 数字在四个地方必须一致（P1）🎯 MVP

**Goal**: 概览、请求明细、会话页、导出对同一批调用给出相同的四项 Token 与合计。

**Independent Test**: 构造含有缓存读写的请求后，四处 Token 与命中率逐项相等（quickstart §3）。

### Tests for User Story 1

- [x] T010 [P] [US1] `tests/gateway/test_usage_tokens.py`：固定样例断言 `total_tokens = 1170`、`input` 不含缓存、`cache_hit_rate = 1000/1100`、`cache_write` 为 0 时命中率为 0 而非报错；断言 `usage_summary` 的 `requests` 只计根请求、`total_tokens` 含 `cache_write`（引用 `data-model.md` → `gateway_requests.cached_tokens`、`gateway_requests.cache_write_tokens`）
- [x] T011 [P] [US1] `tests/apps/api/test_usage_tokens_api.py`：同一 fixture 下 `/usage`、`/usage/report`、`/usage/requests`、`/usage/sessions`、`/usage.csv` 五处 `total_tokens` 与命中率一致；`/usage/sessions` 的 `summary.tokens`/`summary.total_tokens` 分别等于 `input+output` 与四项和

### Implementation for User Story 1

- [x] T012 [US1] `packages/gateway/request_log.py`：修复 `usage_summary()`：`requests` 改为根请求数并移除 `status='ok'` 限制（含失败根请求），accounts/providers/clients/contexts 仍只在成功行聚合；`total_tokens` 补 `cache_write_tokens`、新增 `cache_hit_rate`/`unpriced_requests` 字段；`_row()` 的 `total_tokens` 改为调用 `token_total()`（引用 `data-model.md` → `gateway_requests.cached_tokens`、`gateway_requests.cache_write_tokens`、派生值 `cache_hit_rate`、`total_tokens`）
- [x] T013 [US1] `apps/api/model_control.py`：`usage_sessions` 的 `summary` 增加 `cache_write_tokens`、`tokens`、`total_tokens`、`unpriced_requests`；`daily` 每项同时给出 `tokens` 与 `total_tokens`；`hourly.tokens` 统一为含缓存口径（引用 `data-model.md` → `gateway_requests.input_tokens`、`gateway_requests.cached_tokens`、`gateway_requests.cache_write_tokens`、派生值 `tokens`、`total_tokens`）
- [x] T014 [P] [US1] `apps/web/lib/model-control-api.ts`：补齐新增字段类型（`cache_write_tokens`、`total_tokens`、`cache_hit_rate`、`unpriced*`），`cost_usd: number | null`
- [x] T015 [US1] `apps/web/components/usage/SessionsPanel.tsx`：删除前端二次相加，`含缓存` 消费 `summary.total_tokens`、`不含缓存` 消费 `summary.tokens`，趋势柱与 hover 同步
- [x] T016 [US1] `apps/web/app/usage/page.tsx`：概览卡片改用后端 `total_tokens`/`cache_write_tokens`，请求页汇总与明细的合计直接消费服务端 `total_tokens`（前端不重复计算）
- [x] T052 [US1] `tests/apps/api/test_usage_tokens_api.py` 与 `apps/web/lib/usage-range.test.ts`：构造"无 usage 字段"的会话 → 明细/列表显示"未知"而非 0；中位、p90、均值、排行、趋势不把缺失值当 0；空会话不报错（引用 `data-model.md` → 派生值 `tokens`）
- [x] T053 [US1] `apps/api/model_control.py` 的会话聚合对缺失 Token 输出 `tokens = null` 并附 `tokens_missing: true`；`apps/web/components/usage/SessionsPanel.tsx` 计算 median/p90/排行前过滤缺失值（引用 `data-model.md` → 派生值 `tokens`）

**Checkpoint**: US1 独立可交付（Token 四处一致），其余故事尚未开始也能验收。

---

## Phase 4: User Story 2 - 费用必须能解释，未计价必须显式（P1）

**Goal**: 有价按价算、无价显式标"未计价"、改价/删价/改币种可逆重算。

**Independent Test**: 三个模型（自定义价 / 仅估算价 / 无价）各一次调用，明细与汇总行为符合 quickstart §4.1。

### Tests for User Story 2

- [x] T017 [P] [US2] `tests/model_platform/test_model_pricing.py`：`estimate_cost` 无自定义价且无估算价时返回 `None`；有价返回数值（含 0 token → 0.0）；`resolve_price` 优先级为 自定义 > 估算 > None（引用 `data-model.md` → 价格解析优先级）
- [x] T018 [P] [US2] `tests/gateway/test_usage_cost.py`：`reprice_usage(force=True)` 在删价后把 `cost_usd` 置 `NULL`；有价行重算后金额正确；重算不改变任何 Token 字段（引用 `data-model.md` → `gateway_requests.cost_usd` 的 NULL 语义）
- [x] T019 [P] [US2] `tests/apps/api/test_usage_cost_api.py`：请求行含 `unpriced: true` 且 `cost_usd = null`；汇总含 `unpriced_requests`；`DELETE /prices` 后重新查询历史行变为未计价

### Implementation for User Story 2

- [x] T020 [US2] `packages/model_platform/pricing.py`：`estimate_cost` 无价返回 `None`，新增 `resolve_price(model_id, custom_price)`；保留既有调用签名兼容（引用 `data-model.md` → 价格解析优先级、`gateway_requests.cost_currency`）
- [x] T021 [US2] `packages/gateway/service.py`：`_cost_for` 透传 `None`，写入 `cost_usd = NULL` 而不是 0
- [x] T022 [US2] `packages/gateway/request_log.py`：`_row()` 保留 `cost_usd = null` 并派生 `unpriced`；`reprice_usage` 全表重算并写 `NULL`（删除"仅 cost>0 才更新"分支）（`unpriced = cost_usd IS NULL AND billable = 1`，`billable=0` 行写 NULL 但不计未计价；引用 `data-model.md` → `gateway_requests.cost_usd` 的 NULL=未计价语义、`gateway_requests.billable`、派生值 `unpriced`）；同时在 `apps/api/main.py` 的会话扫描循环中确认 `import_session_usage` → `reprice_usage` 复用同一实现（导入后自动重算，对应 FR-013，无需新分支）
- [x] T023 [US2] `packages/model_platform/usage_alerts.py`：阈值累计跳过 `cost_usd = null` 的行，避免未计价被当成 0 元计入日费用
- [x] T024 [US2] `apps/web/app/usage/page.tsx`：明细费用列渲染 `未计价`；请求页汇总显示 `N 个模型未计价`；`cost_usd` 为 `null` 时不调用 `toFixed`；未计价提示只统计 `billable=1` 的行（引用 `data-model.md` → 派生值 `unpriced`）
- [x] T025 [US2] `apps/web/lib/model-control-api.ts`：`UsageRequestRow` 增加 `unpriced: boolean`，费用相关类型允许 `null`
- [x] T054 [US2] `tests/gateway/test_usage_cost.py`：会话用量导入后（`import_session_usage` → `reprice_usage`）无价模型写入 `NULL`、有价模型写入金额（对应 FR-013；引用 `data-model.md` → `gateway_requests.cost_usd`）

**Checkpoint**: US2 独立可交付（费用可解释、可逆）。

---

## Phase 5: User Story 3 - 筛选条件必须同时作用于列表、汇总、图表和导出（P2）

**Goal**: 任一筛选组合在列表、汇总、趋势、热力图、来源卡、聚合、CSV 上描述同一批请求。

**Independent Test**: 选择四条件组合后对比列表行数、汇总、图表数据点与 CSV 行数（quickstart §4.2）。

### Tests for User Story 3

- [x] T026 [P] [US3] `tests/gateway/test_usage_filters.py`：四条件（时间/状态/Agent/模型）两两组合下，`usage_report` 的 `summary`/`daily`/`hourly`/`heatmap`/`breakdown` 与 `query_requests` 的 `summary` 结果一致；不匹配行不得出现在任何一处
- [x] T027 [US3] `tests/gateway/test_usage_filters.py`：`export_csv` 行集合 = 根请求 ∩ 筛选，重试 attempt 子行不出现；`provider/account_name/client_name` 额外参数仍生效
- [x] T028 [P] [US3] `tests/apps/api/test_usage_filters_api.py`：`/usage.csv` 的 `total` 与 `/usage/requests` 的 `total` 相等；空结果时 `requests` 为空数组且 `summary.requests = 0`

### Implementation for User Story 3

- [x] T029 [US3] `packages/gateway/request_log.py`：`usage_report` 的 `heat_rows` 接入 `FilterSpec`（53 周窗口 + 当前 status/agent/model/search），`breakdown`/`daily_series`/`hourly_series` 保持同一 `where`
- [x] T030 [US3] `packages/gateway/request_log.py`：`export_csv` 增加 `parent_request_id IS NULL`（D15），参数集与 `query_requests` 对齐，超出 50 万行时按时间倒序截断
- [x] T031 [US3] `apps/web/app/usage/page.tsx`：修正请求页文案为「被拒绝的请求计入请求数，但不计费」（FR-027）；明细行展示可计费标记与"重试后成功"状态，可计费列以 `billable` 为数据源（对应 FR-008、FR-009；引用 `data-model.md` → `gateway_requests.billable`）
- [x] T032 [US3] `apps/web/app/usage/page.tsx`：筛选无结果时渲染解释性空状态，汇总与图表显示空态而不是 0 值图形（引用 `contracts/usage-api.md` §2 空数据约定）
- [x] T055 [US3] `tests/apps/api/test_usage_filters_api.py` 与 `apps/web/app/usage/page.billable.test.tsx`：`billable=0` 的行仍在列表/汇总/CSV 中，明细可见可计费标记与"重试后成功"状态；被拒绝行 `unpriced = false` 且不计入 `unpriced_requests`（对应 FR-008、FR-009；引用 `data-model.md` → `gateway_requests.billable`、派生值 `unpriced`）
- [x] T056 [P] [US3] `apps/web/lib/model-control-api.test.ts`：桌面分支（`window.pywebview.api.save_usage_csv` 存在）导出不创建 `<a>`、不改变 `location`（对应 FR-016）

**Checkpoint**: US3 独立可交付（筛选一致性 + CSV 可信）。

---

## Phase 6: User Story 4 - 会话活跃时长与项目/模型下钻口径稳定（P2）

**Goal**: 5 分钟空闲阈值贯穿汇总与下钻；缺失耗时字段显式标注。

**Independent Test**: 3 分钟 / 20 分钟间隔样例的活跃时长与排行下钻一致（quickstart §4.3）。

### Tests for User Story 4

- [x] T033 [P] [US4] `tests/gateway/test_usage_active.py`：同一会话 00:00 / 00:03 / 00:20 三个请求 → `active_seconds = 180`；跨 Agent 不串会话；空会话不报错（引用 `data-model.md` → 派生值 `active_seconds`）
- [x] T034 [P] [US4] `tests/apps/api/test_usage_sessions_api.py`：`/usage/sessions` 按 `project`/`model` 下钻后 `summary.tokens` 与排行项一致；`sessions[].active_seconds` 与汇总之和相等

### Implementation for User Story 4

- [x] T035 [US4] `packages/gateway/request_log.py`：`session_active` 的 5 分钟阈值改为常量并接入 `FilterSpec`，保证与 `session_rows` 使用同一 `where`（引用 `data-model.md` → 派生值 `active_seconds`）
- [x] T036 [P] [US4] `apps/web/components/usage/SessionsPanel.tsx`：项目/模型排行整行可点击（键盘可达），下钻后汇总与排行数字一致；hover 提示与点击区域一致
- [x] T037 [US4] `apps/web/app/usage/page.tsx`：会话缺少逐请求耗时/首字耗时时显示"未记录/估算"标注，不显示 0

**Checkpoint**: US4 独立可交付（活跃时长可信）。

---

## Phase 7: User Story 5 - 刷新周期与时间范围按本地边界生效（P3）

**Goal**: 刷新只作用于当前标签；日界线由 `day_start` 决定；热力图日期键用本地日期。

**Independent Test**: `day_start=06:00` 时 03:00 查看"今天"落在前一天 06:00；只有当前标签按周期请求（quickstart §4.4）。

### Tests for User Story 5

- [x] T038 [P] [US5] `apps/web/lib/usage-range.test.ts`：`usageRange("today"|"7d"|"30d"|"90d", dayStart, now)` 的边界（含 `now` 在日界线之前/之后、跨月、`24h` 例外）；`localDateKey(date)` 在本地 00:30 与 23:30 都返回当天；服务端 `total_tokens` 与前端展示一致（引用 `data-model.md` → 派生值 `total_tokens`）
- [x] T039 [P] [US5] `apps/web/app/usage/page.test.tsx`（或 `SessionsPanel.test.tsx`）：切换刷新周期后仅当前标签触发一次请求；切换"含缓存"后趋势值来自后端字段
- [x] T040 [P] [US5] `tests/gateway/test_usage_heatmap.py`：`heatmap` 的 `bucket` 与账本本地日期一致；`start/end` 为空时覆盖 53 周窗口

### Implementation for User Story 5

- [x] T041 [US5] 新建 `apps/web/lib/usage-range.ts`：导出 `usageRange()`、`localDateKey()`、`dayStartInstant()`、`tokenPercentiles()`（纯函数、无副作用）
- [x] T042 [US5] `apps/web/app/usage/page.tsx`：请求页时间范围改用 `usageRange(period, dayStart, now)`，`dayStart` 从 `getAppSettings()` 读取；热力图栅格与 tooltip 改用 `localDateKey()`
- [x] T043 [US5] `apps/web/components/usage/SessionsPanel.tsx` 与 `ContextPanel.tsx`：时间范围改用 `usageRange()`，删除各自的 `setHours` 实现
- [x] T044 [US5] `apps/web/app/usage/page.tsx`：刷新定时器改为仅在当前标签生效（保留 tick 方案但断言非激活标签不请求），并在切换周期时清理旧定时器
- [x] T045 [US5] `packages/gateway/request_log.py`：`heat_rows` 的窗口固定为最近 370 天（`date('now','-370 day')`）、不接受 `start/end` 裁剪，分桶保持本地 `substr(created_at,1,10)`（引用 `data-model.md` → `gateway_requests.created_at` 的本地时间语义）

**Checkpoint**: US5 独立可交付（日界与刷新正确）。

---

## Phase 8: Polish & Cross-Cutting Concerns

**Purpose**: 跨故事的验收、文档与性能。

- [x] T046 [P] 更新 `specs/009-product-functional-reference/spec.md`：§5.1.3 日界线改为 `day_start`、§5.1.4 总请求=根请求、§10.3 固定样例补 `cache_write` 与命中率
- [x] T047 [P] 核对 `specs/010-usage-metrics-contract/contracts/usage-api.md` 与实现逐字段一致（新增 `X-Truncated`、错误码、空状态），修正偏差
- [x] T048 [P] 隐私核对：确认 `gateway_requests`、会话元数据缓存、`/usage/context` 响应均不含提示词正文（FR-023），运行记录页仍标注"不作为账单"（FR-024）
- [x] T049 [P] 性能实测：5 万条账本下 `/usage/requests` p95 < 200ms、`/usage/report` p95 < 1s、`/local-sessions` < 500ms，记录到 `quickstart.md` §4.7
- [x] T050 全量回归：`.venv/bin/pytest -q`、`cd apps/web && pnpm test && pnpm lint` 全绿；确认无 `cost_usd` 为 `null` 导致的渲染异常
- [x] T051 [P] 将 `specs/010-usage-metrics-contract/audit-implementation-vs-reference.md` 标记为已消费（保留 §1–§8 与决议记录），不删除；在 `plan.md` 的 Documentation 树中标注其为审计输入而非交付物
- [x] T057 `tests/agent_platform/test_local_sessions.py`：截断 JSON、zstd 损坏、缺 usage 字段三类日志各返回部分结果、不抛 500（对应 SC-009；同文件跟在 T006 后）
- [x] T058 将 T052–T057 并入依赖图与 MVP 范围，并复跑 `/speckit.analyze` 确认 High 归零（**流程任务，不映射 FR/SC**）

---

## Dependencies & Execution Order

### Phase 依赖

```text
Phase 1 (T001–T003)
   └─▶ Phase 2 (T004–T009)
          ├─▶ US1 (T010–T016, T052–T053)  ─┐
          ├─▶ US2 (T017–T025, T054)        ─┤ 四者可并行推进，
          ├─▶ US3 (T026–T032, T055–T056)   ─┤ 但 US3 的 CSV 断言依赖 US1 的 total_tokens
          └─▶ US5 (T038–T045)              ─┘
                    US4 (T033–T037) 依赖 Phase 2 的 FilterSpec 与 US1 的 sessions 字段
                          └─▶ Phase 8 (T046–T051, T057–T058)
```

- **US1 → US4**：US4 的会话汇总断言依赖 US1 的 `tokens`/`total_tokens` 字段。
- **US1 → US3**：CSV 的 `total_tokens` 列依赖 US1 的 `token_total()`。
- **US2 独立**：只依赖 Phase 2 的 `_row()` 改动点，可与 US1 并行。
- **US5 独立**：前端纯函数与热力图窗口，不触碰费用与筛选语义。
- **Phase 8 最后**：文档与全量回归依赖全部故事完成。

### 故事内顺序

测试任务（T010/T011、T017–T019、T026–T028、T033/T034、T038–T040、T052、T054、T055、T056、T057）
必须先失败，再进入实现任务；实现任务按"账本层 → API 层 → 前端"推进，避免前端等后端。
注：T052–T058 为分析补遗任务，按阶段归属使用，ID 分配晚于执行位置。

## Parallel Execution Examples

**US1**

```text
并行：T010（账本测试） + T011（API 测试） + T014（前端类型） + T052（缺失 Token 测试）
串行：T010/T011 红 → T012（账本实现）→ T013（API 汇总）→ T015/T016（前端）→ T053（缺失值聚合）
```

**US2**

```text
并行：T017（pricing 测试） + T019（API 测试） + T018（reprice 测试） + T024（前端未计价）
串行：T020（estimate_cost None）→ T021（service）→ T022（_row/reprice）→ T054（导入后重算）→ T023（告警）
并行收尾：T025（类型）
```

**US3**

```text
并行：T026（filters 测试） + T028（API filters 测试） + T055（拒绝行） + T056（导出）
串行：T027（同文件，跟 T026 后）→ T029（report/heatmap 过滤）→ T030（CSV 根请求）→ T031 + T032（文案与空态）
```

**US5**

```text
并行：T038 + T039 + T040
串行：T041（纯函数）→ T042/T043（面板接入）→ T044（刷新）→ T045（热力图窗口）
```

## Implementation Strategy

**MVP 范围**：Phase 1 + Phase 2 + **US1**（T001–T016 + T052–T053）。
理由：Token 四处一致是其余所有指标的地基；单独交付即可让用户信任概览与明细数字，且不依赖费用与日界改动。

**增量交付顺序**（每次一个可独立验收的切片）：

1. **MVP**：US1（Token 一致）。
2. US2（费用可解释、未计价可逆）——用户最容易被错误金额误导。
3. US3（筛选一致 + CSV 可信）。
4. US4（活跃时长与下钻）。
5. US5（日界线与刷新）。
6. Phase 8 文档与性能。

**风险点**：

- T007（缓存格式 v2）会改变缓存文件结构，需保证旧 v1 自动失效而不是崩溃（T006 已覆盖）。
- T030（CSV 截断）需确认 `X-Truncated` 头与桌面原生保存链路兼容。
- T042（`day_start`）会让历史"今天"数字变化，需在发布说明中提示。

## Notes

- 所有实现任务遵循"测试先红"：对应测试任务未通过前不得合并实现。
- `[P]` 仅用于不同文件且无未完成依赖的任务；同一文件内的改动串行执行。
- 每完成一个 Phase 运行该故事对应的独立验证（quickstart 对应小节），再进入下一 Phase。
