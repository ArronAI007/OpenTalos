---

description: "Task list for 会话与用量界面一致性修复"
---

# Tasks: 会话与用量界面一致性修复

**Input**: Design documents from `specs/011-ui-consistency-fixes/`

**Prerequisites**: plan.md、spec.md（5 个用户故事 / 16 FR）、research.md（R1–R7）、data-model.md、
contracts/（local-sessions-api、appearance-cache）、quickstart.md

**Tests**: 必要 —— 宪法 I 要求 TDD；每个故事的测试任务必须先红。

**Organization**: 按用户故事分组，每个故事可独立实现与验证。

## Format: `[ID] [P?] [Story] Description`

- **[P]**: 不同文件、无未完成依赖
- **[Story]**: US1–US5
- 每条任务带精确文件路径

---

## Phase 1: Setup（测试脚手架）

**Purpose**: 让 US1/US2/US4 的测试可以独立起跑。

- [x] T001 [P] `tests/apps/api/conftest.py`：新增 `local_sessions_api` 夹具（临时 home + 临时 `chat.db` + `LocalSessionService` + 账本），供 US1 使用
- [x] T002 [P] `apps/web/lib/session-resume.test.ts`：写出失败用例——五个来源、空 `cwd`、含单引号 `cwd`（`data-model.md` → 继续命令映射）
- [x] T003 [P] `apps/web/lib/appearance.test.ts`：写出失败用例——缓存往返、`v` 不匹配回退、字段类型错误回退、`toAppearance` 白名单（`data-model.md` → 外观本地缓存）

**Checkpoint**: 三个测试文件就位且为红。

---

## Phase 2: Foundational（阻塞性前置）

**Purpose**: 会话 Token 的账本聚合，是 US1 的数据基础。

- [x] T004 [P] `tests/gateway/test_request_log.py`：断言 `session_tokens_by_session()` 按 `(client_name, session_id)` 聚合、返回 `Σ(input+output)`（不含缓存）、同会话多次导入不重复累加（`data-model.md` → 会话 Token 聚合视图）
- [x] T005 `packages/gateway/request_log.py`：实现 `session_tokens_by_session()`（单条 SQL，复用 `source='session'` 与根请求过滤）

**Checkpoint**: 聚合层绿，US1 可以开始。

---

## Phase 3: User Story 1 - 会话列表显示 Token（P1）🎯 MVP

**Goal**: 左侧会话列表显示真实 Token，缺数据时显示"未知"。

**Independent Test**: 有用量记录的会话显示数值；无 usage 字段的会话显示"未知"；同 id 不同来源不串值。

### Tests for User Story 1

- [x] T006 [P] [US1] `tests/apps/api/test_local_sessions_usage.py`：有账本记录 → `tokens` 正确；无记录 → `tokens=null` + `tokens_missing=true`；同 id 不同来源不串值；重复导入不重复计数（`data-model.md` → 本地会话条目 `tokens`、`tokens_missing`）

### Implementation for User Story 1

- [x] T007 [US1] `packages/agent_platform/sessions.py`：`list_sessions_fast()` 返回 `tokens: None` 与 `tokens_missing: true`，保留 `total_tokens` 兼容字段（`data-model.md` → 本地会话条目）
- [x] T008 [US1] `apps/api/local_session_routes.py`：从 `GatewayRequestLog.session_tokens_by_session()` 取数，按 `(source_name, session_id)` 合并进 `sessions[]`
- [x] T009 [P] [US1] `apps/web/lib/local-sessions-api.ts`：类型补 `tokens: number \| null`、`tokens_missing: boolean`
- [x] T010 [US1] `apps/web/app/conversations/page.tsx`：Token 列渲染 `tokens ?? "未知"`，并在全部未知时显示"会话用量索引尚未完成"（`contracts/local-sessions-api.md` §1）

**Checkpoint**: US1 独立可验收（quickstart §3.1）。

---

## Phase 4: User Story 2 - 继续命令与来源匹配（P1）

**Goal**: 五种来源各用正确命令；未知来源不猜。

**Independent Test**: 五个来源的命令正确率 100%；DSH/WorkBuddy 显示"不支持"且无复制按钮。

### Implementation for User Story 2

- [x] T011 [US2] `apps/web/lib/session-resume.ts`：实现 `resumeFor(source, sessionId, cwd)`，返回 `{command, reason}`；`pi` 用 `--session`；`dsh`/`workbuddy` 返回 unsupported；`cwd` 空省略 `cd` 段；单引号转义（`data-model.md` → 继续命令映射）
- [x] T012 [P] [US2] `apps/web/lib/local-sessions-api.ts`：删除本地 `resumeCommand`，改为从 `session-resume.ts` 重新导出保持兼容
- [x] T013 [US2] `apps/web/components/conversations/LocalSessionDetailDialog.tsx`：使用 `resumeFor`；`command === null` 时禁用复制并显示 `reason`
- [x] T014 [US2] `apps/web/components/usage/SessionsPanel.tsx`：删除内联映射，改用 `resumeFor`；unsupported 时按钮禁用并给 tooltip
- [x] T015 [P] [US2] `apps/web/components/usage/SessionsPanel.test.tsx`：断言 DSH 会话无可用复制命令、Codex 会话命令正确（`data-model.md` → 继续命令映射）

**Checkpoint**: US2 独立可验收（quickstart §3.2）。

---

## Phase 5: User Story 3 - 请求明细列语义唯一（P2）

**Goal**: 删除重复的"发送模型"列，表头与数据一一对应。

**Independent Test**: 明细表不存在重复字段列；模型筛选与"实际模型"列一致。

### Tests & Implementation for User Story 3

- [x] T016 [P] [US3] `apps/web/lib/usage-columns.test.ts`：断言请求明细列键唯一、且不含两个指向 `model_requested` 的列（`data-model.md` → 请求明细列）
- [x] T017 [US3] `apps/web/lib/usage-columns.ts`：新增列定义（键 + 中文表头，16 列）
- [x] T018 [US3] `apps/web/app/usage/page.tsx`：表头改为从列定义生成，删除"发送模型"单元格

**Checkpoint**: US3 独立可验收（quickstart §3.3）。

---

## Phase 6: User Story 4 - 外观冷启动即生效（P2）

**Goal**: 任意入口首屏应用全部外观项。

**Independent Test**: 预设外观后冷启动直接进 `/usage`，六项外观立即生效且无闪烁。

### Implementation for User Story 4

- [x] T019 [US4] `apps/web/lib/appearance.ts`：实现 `readCachedAppearance` / `applyAppearance` / `rememberAppearance` / `toAppearance`（迁移设置页现有 DOM 逻辑；`data-model.md` → 外观本地缓存、`contracts/appearance-cache.md`）
- [x] T020 [US4] `apps/web/components/shell/AppShell.tsx`：挂载时先应用本地缓存，再 `getAppSettings()` 应用并回写；失败静默降级
- [x] T021 [US4] `apps/web/app/settings/page.tsx`：删除本地 `applyAppearance`，改用共享模块（即时应用 + 写缓存）
- [x] T022 [P] [US4] `apps/web/lib/appearance.test.ts`：`hydrateAppearance` 预置缓存后断言 `<html>` 带 `dark`、`data-text-size`、`--color-accent`，服务端值覆盖并回写缓存，失败时保留缓存（`contracts/appearance-cache.md` §3）

**Checkpoint**: US4 独立可验收（quickstart §3.4）。

---

## Phase 7: User Story 5 - 主题/语言同源（P3）

**Goal**: 主题与语言走同一套启动应用与缓存逻辑。

**Independent Test**: 深色 + English 冷启动无白闪、无中英混排。

### Implementation for User Story 5

- [x] T023 [US5] `apps/web/lib/appearance.ts`：缓存同时写入 `opentalos.language`（供 `useLocalizedDom` 消费），并保留 `opentalos.theme` 兼容键
- [x] T024 [US5] `apps/web/components/shell/AppShell.tsx`：语言优先读外观缓存，其次旧键；`opentalos-settings-changed` 事件保持不变
- [x] T025 [P] [US5] `apps/web/lib/appearance.test.ts`：断言 `rememberAppearance` 同时写入两个兼容键且不写非外观字段

**Checkpoint**: US5 独立可验收。

---

## Phase 8: Polish & Cross-Cutting Concerns

- [x] T026 [P] `specs/009-product-functional-reference/spec.md`：§3.4.3「Token / 继续」与 §5.1.5 明细列描述与实现对齐
- [x] T027 [P] 运行 `quickstart.md` §2 自动化与 §3 手工场景，记录结果
- [x] T028 全量回归：`.venv/bin/pytest -q`、`cd apps/web && pnpm test && pnpm lint`
- [x] T029 [P] 核对删除内联映射后无死代码：`grep -rn "pi --resume" apps/web` 应为 0 命中

---

## Dependencies & Execution Order

```text
Phase 1 (T001–T003)
   └─▶ Phase 2 (T004–T005)
          ├─▶ US1 (T006–T010)
          ├─▶ US2 (T011–T015)   # 依赖 T002 的测试
          ├─▶ US3 (T016–T018)
          ├─▶ US4 (T019–T022)   # 依赖 T003 的测试
          └─▶ US5 (T023–T025)   # 依赖 US4 的 appearance.ts
                          └─▶ Phase 8 (T026–T029)
```

- **US1 → 无**：只依赖 Phase 2 的聚合。
- **US5 → US4**：共用 `appearance.ts`，需在 T019 之后。
- **US2/US3 独立**：仅前端，可与 US1 并行。
- **Phase 8 最后**：文档与回归依赖全部故事。

## Parallel Execution Examples

**US1**

```text
并行：T006（API 测试） + T009（前端类型）
串行：T006 红 → T007（service）→ T008（路由合并）→ T010（列表渲染）
```

**US2**

```text
并行：T002（测试已写好）+ T011（实现）+ T015（组件测试）
串行：T011 → T013/T014（两处 UI 接入）→ T012（API 模块改导出）
```

**US4**

```text
并行：T019（模块）+ T022（组件测试）
串行：T019 → T020（AppShell）→ T021（设置页复用）
```

## Implementation Strategy

**MVP**: Phase 1 + Phase 2 + **US1**（T001–T010）。会话列表 Token 是用户最直接可见的缺陷，且不涉及命令
生成与外观启动的时序问题，适合先交付验证。

**增量顺序**: US1 → US2 → US3 → US4 → US5 → Polish。

**风险点**

- T008 的合并必须用 `(source_name, session_id)`，否则同名 id 会串值（T006 已覆盖）。
- T019 迁移 `applyAppearance` 时不能改变现有 CSS 变量名（`--ui-font`、`--code-font`、`--wallpaper-image`、
  `--color-accent`、`data-text-size`、`contrast-more`），否则外观会整体失效。
- T020 必须先应用本地缓存再请求设置，否则冷启动会白闪（SC-005）。
- T015 的组件测试需 mock `fetchUsageSessions`，避免真实网络。

## Notes

- `[P]` 仅用于不同文件且无未完成依赖的任务。
- 每个 Phase 结束跑对应 quickstart 小节，再进入下一个。
- 提交建议：按 US 拆分（`feat(usage): …`、`feat(sessions): …`、`feat(web): …`）。
