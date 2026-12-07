---

description: "Task list for 设置项清理与生效保证"
---

# Tasks: 设置项清理与生效保证

**Input**: Design documents from `specs/012-settings-hygiene/`

**Prerequisites**: plan.md、spec.md（5 个用户故事 / 14 FR）、research.md（R1–R6）、data-model.md、
contracts/settings-api.md、quickstart.md

**Tests**: 必要 —— 宪法 I（TDD）；键集合快照与导入语义必须先用失败测试锁定。

**Organization**: 按用户故事分组；US2 的删除动作依赖 Phase 2 的单表化。

## Format: `[ID] [P?] [Story] Description`

- **[P]**: 不同文件、无未完成依赖
- **[Story]**: US1–US5
- 每条任务带精确文件路径

---

## Phase 1: Setup（测试脚手架）

**Purpose**: 用测试锁定"目标键集合"与导入语义，避免边删边漂。

- [x] T001 [P] `tests/model_platform/test_app_settings.py`：新增键集合快照（**红**）——`sorted(SETTINGS_SPEC)` 必须恰为 data-model.md §2 的 21 个键
- [x] T002 [P] `tests/apps/api/test_settings_routes.py`：新增导入/导出用例（**红**）——未知键忽略并回 `ignored`、已知键类型错误整体 400、导出只含 21 键、reset 不复活死键（`contracts/settings-api.md` §4–§5）
- [x] T003 [P] `apps/web/lib/allowance.test.ts`：新增额度展示用例（**红**）——`used`/`left`/`limit<=0` 三种取值（`data-model.md` → 额度展示）

**Checkpoint**: 三个测试文件就位且为红。

---

## Phase 2: Foundational（单表化）

**Purpose**: 一张 `SETTINGS_SPEC` 同时驱动默认值、校验与导出白名单；后续删除键只改这一处。

- [x] T004 `packages/model_platform/app_settings.py`：引入 `SettingSpec`（`kind`/`default`/`choices`/`minimum`/`maximum`/`exportable`）与 `SETTINGS_SPEC`，由它派生 `DEFAULT_SETTINGS`、`normalize()` 校验与导出白名单（`data-model.md` → 设置注册表）
- [x] T005 `apps/api/settings_routes.py`：导入/导出/reset 改用 `SETTINGS_SPEC`；导入返回 `{ok, applied, ignored}`；非法键整体 400（`contracts/settings-api.md` §5）
- [x] T006 [P] `apps/web/lib/settings-api.ts`：新增 `SETTINGS_KEYS` 目标常量（21 键，供测试与后续类型引用）；**本阶段不改 `AppSettings` 类型**，避免在前端仍引用死键时出现中间态编译失败

**Checkpoint**: 单表化完成；接下来删键只动 `SETTINGS_SPEC` 与前端类型。
（前端类型直到 US2 的 T012+T013 同批才收敛；Phase 2 结束时 `pnpm test` 若因死键类型未删而报错，属预期）

---

## Phase 3: User Story 1 - 界面上的设置必须真的起作用（P1）

**Goal**: 消除"有入口无消费"，首项是额度显示。

**Independent Test**: 设置页每个控件都有可观察行为；`allowance_display` 切换后配额卡片变化。

### Implementation for User Story 1

- [x] T007 [US1] `apps/web/lib/allowance.ts`：实现 `allowanceValue(quota, mode)`（`used = limit - remaining`；`left = remaining`；`limit<=0` 回退 remaining + `未记录上限`）（`data-model.md` → 额度展示）
- [x] T008 [US1] `apps/web/app/usage/page.tsx`：配额余额卡片消费 `allowanceValue` 与 `settings.allowance_display`（`contracts/settings-api.md` §6）
- [x] T009 [US1] `apps/web/app/settings/page.tsx`：核对其余 20 个保留控件的消费点，确认"控件 → 消费点"一一对应；无消费点的控件在本阶段删除或补消费（`data-model.md` → 保留键）
- [x] T010 [P] [US1] `apps/web/lib/allowance.test.ts`：断言切换 `allowance_display` 后主值/副标题按契约变化（`contracts/settings-api.md` §6）；页面接线由类型与 lint 约束

**Checkpoint**: US1 独立可验收（quickstart §3.1–3.2）。

---

## Phase 4: User Story 2 - 删除不生效的配置项（P1）

**Goal**: 删掉 41 个死键（含 FR-009 的 `colorblind`），键集合收敛为 21。

**Independent Test**: 键快照测试通过；导入旧 JSON 只保留已知键；导出无死键。

### Implementation for User Story 2

- [x] T011 [US2] `packages/model_platform/app_settings.py`：从 `SETTINGS_SPEC` 删除附录 A 的 41 个键，删除对应校验分支与 `_BOOL_KEYS` 残留（`data-model.md` → 删除键）
- [x] T012 [P] [US2] `apps/web/lib/settings-api.ts`：将 `AppSettings` 收敛为 21 键（删除 41 字段），并与 T006 的 `SETTINGS_KEYS` 保持一致；此任务必须与 T013 同批提交以保持类型可编译
- [x] T013 [P] [US2] `apps/web/app/settings/page.tsx`：删除与死键相关的默认值、控件与导入语句
- [x] T014 [US2] 清理仓库内对死键的残留引用：`apps/desktop/*`、`apps/web/lib/*` 中的读取分支（`grep -rn "<key>" packages apps` 应为 0 命中；`timezone`/`github_token` 的同名无关引用必须保留）
- [x] T015 [P] [US2] `tests/model_platform/test_app_settings.py`：补"未知键被忽略且不写入"的单元断言（`data-model.md` → 设置快照）

**Checkpoint**: US2 独立可验收（quickstart §3.3–3.4）。

---

## Phase 5: User Story 3 - 未接入的模型设置给出结论（P2）

**Goal**: `image_model` / `search_model` 在独立路由实现前不出现。

**Independent Test**: 设置页与 `GET /api/settings` 均不含这两个键；文档注明原因。

### Implementation for User Story 3

- [x] T016 [US3] `packages/model_platform/app_settings.py`：确认两键已不在 `SETTINGS_SPEC`；在模块 docstring 记录"独立图片/搜索模型路由未实现，故不提供设置"（`data-model.md` → 保留键注）
- [x] T017 [P] [US3] `tests/model_platform/test_app_settings.py`：断言 `image_model`/`search_model` 既不在 spec 也不在默认值，且 `PUT /api/settings` 传该键被忽略（`contracts/settings-api.md` §2）

**Checkpoint**: US3 独立可验收。

---

## Phase 6: User Story 4 - 外观无入口项二选一（P2）

**Goal**: `colorblind` 按 research R4 删除（键 + 样式 + 读取）。

**⚠️ 跨特性依赖**: 外观应用逻辑在 `apps/web/lib/appearance.ts`（`011-ui-consistency-fixes` 的 T019）。
若 011 尚未实现，本阶段改为在 `apps/web/app/settings/page.tsx` 的 `applyAppearance` 中删除该行，并在 011 落地后复核。

### Implementation for User Story 4

- [x] T018 [US4] `apps/web/lib/appearance.ts`（或 011 落地前的 `apps/web/app/settings/page.tsx`）：删除 `colorblind` 的 `classList.toggle` 与缓存字段
- [x] T019 [P] [US4] `apps/web/app/globals.css`：删除 `.colorblind` 相关样式（若存在）；确认无悬空选择器
- [x] T020 [P] [US4] `tests/model_platform/test_app_settings.py`：断言 `colorblind` 已从键集合移除（并入 T001 快照）

**Checkpoint**: US4 独立可验收（research R4）。

---

## Phase 7: User Story 5 - 清理不破坏既有设置（P3）

**Goal**: 旧 JSON 导入、非法输入、恢复默认三条路径都安全。

**Independent Test**: 新旧混合 JSON 导入后保留键值零丢失；非法值不产生部分写入。

### Implementation for User Story 5

- [x] T021 [US5] `tests/apps/api/test_settings_routes.py`：补"新旧混合导入 + 再导出"的黄金用例，断言保留键值逐个不变（`contracts/settings-api.md` §5）
- [x] T022 [US5] `apps/api/settings_routes.py`：导入前做整体校验（先全部校验再写入），确保非法输入零写入（`contracts/settings-api.md` §5）
- [x] T023 [P] [US5] `tests/apps/api/test_settings_routes.py`：断言 reset 后价格、Provider 账号、隐私规则不受影响（`contracts/settings-api.md` §3）

**Checkpoint**: US5 独立可验收（quickstart §3.3–3.5）。

---

## Phase 8: Polish & Cross-Cutting Concerns

- [x] T024 `specs/009-product-functional-reference/spec.md`：§6 设置清单重写为 21 键，并注明"托盘/快捷键等桌面能力未实现"（**本任务是 §6 的唯一 owner**；013 只校验、不改写）
- [x] T025 [P] 运行 `quickstart.md` §2 自动化与 §3 手工场景，记录结果
- [x] T026 全量回归：`.venv/bin/pytest -q`、`cd apps/web && pnpm test && pnpm lint`
- [x] T027 [P] 复核 `apps/desktop/tray.py` 只使用 `tray_show_usage` / `tray_show_cost` / `tray_refresh_minutes`，未引用已删除键

---

## Dependencies & Execution Order

```text
Phase 1 (T001–T003)
   └─▶ Phase 2 (T004–T006)
          ├─▶ US1 (T007–T010)
          ├─▶ US2 (T011–T015)  # 删除依赖 T004 的单表
          ├─▶ US3 (T016–T017)  # 依赖 US2 的键集合
          ├─▶ US4 (T018–T020)  # 依赖 011 的 appearance.ts（见跨特性依赖）
          └─▶ US5 (T021–T023)  # 依赖 T005 的导入实现
                          └─▶ Phase 8 (T024–T027)
```

- **US2 → US3/US4**：后两者是删除工作的一部分，须在键集合收敛后确认。
- **US5 → T005**：导入语义已改，US5 只补黄金用例与零写入保证。
- **US1 独立**：额度展示不依赖删键。
- **Phase 8 最后**：文档与回归依赖全部故事。

## Parallel Execution Examples

**US1**

```text
并行：T010（渲染测试） + T007（纯函数）
串行：T007 → T008（页面接入）→ T009（控件审计）
```

**US2**

```text
并行：T012（前端类型） + T013（设置页） + T015（单元断言）
串行：T011（后端删除）→ T014（残留引用清理）
```

**US5**

```text
并行：T021（黄金用例） + T023（reset 隔离）
串行：T022（零写入实现）→ 复跑 T021
```

## Implementation Strategy

**MVP**: Phase 1 + Phase 2 + **US1**（T001–T010）。先让"能点的开关都生效"，再做删除；否则删键与补消费
混在一起，无法判断哪一步引入了回归。

**增量顺序**: US1 → US2 → US3 → US4 → US5 → Polish。

**风险点**

- T004 单表化会触碰所有设置读写路径，必须一次跑通全量 pytest 再继续。
- T014 的 `timezone` / `github_token` 有同名无关引用（`datetime.timezone`、隐私规则 id），**不得**一并删除。
- T018 与 011 的 appearance 模块存在文件级冲突；若 011 未落地，按任务内降级方案执行。
- T022 必须"全部校验通过后再写"，否则非法导入会产生部分写入（SC-006）。

## Notes

- `[P]` 仅用于不同文件且无未完成依赖的任务。
- 键集合快照（T001）是本特性的总闸门：任何键的增删都会让它失败。
- 提交建议：`feat(settings): drive defaults, validation and export from one spec table`。
