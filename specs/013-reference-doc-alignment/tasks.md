---

description: "Task list for 需求基线文档与实现对齐"
---

# Tasks: 需求基线文档与实现对齐

**Input**: Design documents from `specs/013-reference-doc-alignment/`

**Prerequisites**: plan.md、spec.md（4 个用户故事 / 14 FR）、research.md（R1–R6）、data-model.md、
contracts/doc-mapping.md、quickstart.md

**Tests**: 必要 —— 宪法 I；校验脚本先由失败用例驱动（错误文档必须报错）。

**Organization**: 按用户故事分组；US1/US2 是文档修正，US3 是防复发的脚本，US4 是口径抽查。

## Format: `[ID] [P?] [Story] Description`

- **[P]**: 不同文件、无未完成依赖
- **[Story]**: US1–US4
- 每条任务带精确文件路径

---

## Phase 1: Setup（测试夹具）

**Purpose**: 用两份最小文档（正确 / 含漂移）驱动脚本设计。

- [x] T001 [P] `tests/test_check_doc_mappings.py`：新增夹具与首个失败用例（**红**）——正确文档 → `findings=[]`；缺失一条路由 → 1 条 `missing_api` 且带行号（`data-model.md` → `Finding`、匹配规则）

**Checkpoint**: 测试就位且为红。

---

## Phase 2: Foundational（解析与匹配核心）

**Purpose**: 路由/表/文档三种解析与匹配规则，是 US1–US3 的共同基础。

- [x] T002 `scripts/check_doc_mappings.py`：实现 `extract_routes()`（`APIRouter(prefix=…)` + `@router.<m>` + `@app.<m>`）（`data-model.md` → `RouteEntry`）
- [x] T003 `scripts/check_doc_mappings.py`：实现 `extract_tables()`（`CREATE TABLE IF NOT EXISTS`）与 `parse_doc()`（§10.1 表格 + §7.4 代码块，记录行号）（`data-model.md` → `DocApiEntry`、`DocTableEntry`、`TableEntry`）
- [x] T004 `scripts/check_doc_mappings.py`：实现匹配器——精确、`*` 前缀（至少 1 条真实路由）、`{id}`/`<task_id>` 占位符逐段匹配、方法缺省时任一方法命中（`contracts/doc-mapping.md` §2–§3）
- [x] T005 `scripts/check_doc_mappings.py`：实现 CLI（`--doc`、`--root`、`--json`）与退出码 0/1/2（`contracts/doc-mapping.md` §1）

**Checkpoint**: 脚本可跑；T001 由红转绿。

---

## Phase 3: User Story 1 - 按文档就能调到真实接口（P1）

**Goal**: §10.1 的每条 API 都对应真实路由。

**Independent Test**: 真实仓库运行校验 → 退出 0；`/api/model-control/import/apply`、`/api/m7/sharing/keys`、`/api/m7/plugins` 均非 404。

### Implementation for User Story 1

- [x] T006 [P] [US1] `tests/test_check_doc_mappings.py`：新增用例——通配前缀下 0 条路由必须报 `missing_api`（防止用 `*` 掩盖缺失）
- [x] T007 [US1] `specs/009-product-functional-reference/spec.md` §10.1：修正 Provider 导入为 `/api/model-control/import/preview`、`/api/model-control/import/apply`
- [x] T008 [US1] `specs/009-product-functional-reference/spec.md` §10.1：把安全与共享改为 `/api/m7/sharing/keys`、`/api/m7/tools/search-keys/*`
- [x] T009 [US1] `specs/009-product-functional-reference/spec.md` §10.1：把资源库插件改为 `/api/m7/plugins`
- [x] T010 [US1] `specs/009-product-functional-reference/spec.md` §10.1：在第三列路径后用括注标注所属服务（API 8400 / Gateway 3421 / DeepResearch 8441 / AgentRL 8420），不新增列（`contracts/doc-mapping.md` §2）
- [x] T011 [US1] 运行 `.venv/bin/python scripts/check_doc_mappings.py`，确认 §10.1 全部通过

**Checkpoint**: US1 独立可验收（quickstart §2–§3）。

---

## Phase 4: User Story 2 - 表名与真实 schema 一致（P1）

**Goal**: §7.4 的表名可直接 `SELECT`。

**Independent Test**: 校验脚本的表检查通过；`plugin_records` 存在、`plugins` 不存在。

### Implementation for User Story 2

- [x] T012 [US2] `specs/009-product-functional-reference/spec.md` §7.4：`plugins` → `plugin_records`，并说明其为插件登记表
- [x] T013 [P] [US2] `tests/test_check_doc_mappings.py`：新增表名用例——写错表名 → `missing_table`；`<!-- external -->` 标注的表跳过（`data-model.md` → `DocTableEntry.external`）
- [x] T014 [US2] 输出"未文档化表"清单；逐条决定补入 §7.4 或标注 `<!-- external -->`，并把决定写进提交说明

**Checkpoint**: US2 独立可验收（quickstart §3）。

---

## Phase 5: User Story 3 - 文档漂移能被自动发现（P2）

**Goal**: 校验脚本可定位漂移、可区分环境错误、可被 CI 调用。

**Independent Test**: 故意改错一处路径 → 退出 1 且打印行号；删除章节锚点 → 退出 2。

### Implementation for User Story 3

- [x] T015 [P] [US3] `tests/test_check_doc_mappings.py`：新增 `--json` 输出用例（`{ok, findings[], counts}`）与退出码 2 用例（锚点缺失）（`contracts/doc-mapping.md` §1）
- [x] T016 [US3] `scripts/check_doc_mappings.py`：实现锚点缺失/文件缺失时的清晰错误信息与退出码 2
- [x] T017 [US3] `scripts/check_doc_mappings.py`：报告排序稳定（按行号），重复运行输出一致（可复现）
- [x] T018 [P] [US3] `specs/013-reference-doc-alignment/quickstart.md`：补充 CI 接入示例命令（仅文档，不修改工作流）

**Checkpoint**: US3 独立可验收（quickstart §4）。

---

## Phase 6: User Story 4 - 口径描述与 010 契约一致（P3）

**Goal**: §5.1/§7.6 的四项口径与 010 契约零差异。

**Independent Test**: 逐条比对日界线、根请求、未计价、拒绝请求四项。

### Implementation for User Story 4

- [x] T019 [P] [US4] `specs/009-product-functional-reference/spec.md` §5.1.3：核对日界线为 `day_start`（24h 例外），与 010 一致
- [x] T020 [P] [US4] `specs/009-product-functional-reference/spec.md` §5.1.4：核对"总请求 = 根请求数（含失败根请求）"
- [x] T021 [US4] `specs/009-product-functional-reference/spec.md` §5.1.3/§5.1.5：核对未计价（`null`，不得写 0）与拒绝请求（计入请求数、不计费）表述
- [x] T022 [P] [US4] `specs/009-product-functional-reference/spec.md` §7.6：补"53 周热力图固定 370 天、不受时间范围裁剪"的例外说明

**Checkpoint**: US4 独立可验收（quickstart §5）。

---

## Phase 7: Polish & Cross-Cutting Concerns

- [x] T023 [P] `specs/009-product-functional-reference/spec.md` §6：**只校验不改写**——断言 §6 列出的键集合等于 `012-settings-hygiene` 的 21 键；发现不一致时报告给 012 的 T024，不直接编辑该节
- [x] T024 全量回归：`.venv/bin/pytest -q tests/test_check_doc_mappings.py` + `.venv/bin/python scripts/check_doc_mappings.py`，并记录校验耗时（`time` / `pytest --durations`），断言 < 10s（SC-005）
- [x] T025 [P] 在 `tests/test_check_doc_mappings.py` 增加断言：Gateway/DeepResearch/AgentRL 条目不计入 findings，且 `<service>` 形式不触发 `missing_api`（`contracts/doc-mapping.md` §4）
- [x] T026 [P] 在 `specs/009-product-functional-reference/spec.md` 顶部维护规则处补一句"路径/表名/口径变更必须同次更新并由脚本校验"

---

## Dependencies & Execution Order

```text
Phase 1 (T001)
   └─▶ Phase 2 (T002–T005)
          ├─▶ US1 (T006–T011)   # 文档修正 + 通配防掩盖
          ├─▶ US2 (T012–T014)   # 表名修正（可与 US1 并行）
          ├─▶ US3 (T015–T018)   # 脚本健壮性（依赖 Phase 2）
          └─▶ US4 (T019–T022)   # 纯文档核对，可并行
                          └─▶ Phase 7 (T023–T026)
```

- **US1 ↔ US2**：改不同章节，可并行。
- **US3 → Phase 2**：需要解析器已就位。
- **US4 独立**：只读核对，不依赖脚本。
- **Phase 7 最后**：§6 由 012 T024 改写；本特性的 T023 只做一致性校验，需在 012 定稿后运行。

## Parallel Execution Examples

**US1**

```text
并行：T007（导入路径）+ T008（共享路径）+ T009（插件路径）+ T006（通配防掩盖测试）
串行：三条文档修正完成后 → T010（标注服务）→ T011（真实校验）
```

**US2**

```text
并行：T012（表名修正）+ T013（表名测试）
串行：T014（全表复核）
```

**US3**

```text
并行：T015（JSON/退出码测试）+ T018（CI 文档）
串行：T016（错误信息）→ T017（稳定排序）
```

## Implementation Strategy

**MVP**: Phase 1 + Phase 2 + **US1**（T001–T011）。先让"文档路径可用"这一最高频踩坑点闭环，并顺手
得到脚本骨架；US2 只是同一脚本的另一条检查，紧随其后。

**增量顺序**: US1 → US2 → US3 → US4 → Polish。

**风险点**

- T004 的通配匹配若允许"前缀下 0 条也算过"，校验会退化为假通过（T006 专门锁定）。
- T012 只改文档不改代码：不要为 `plugins` 表加视图或别名（spec 明确不加兼容别名）。
- T014 可能发现文档漏列新表（如 `gateway_sharing_config`）；补充前先确认表确实存在。
- T019–T022 是"核对"而非"重写"：010 已落地的口径照抄即可，避免二次表述漂移。

## Notes

- `[P]` 仅用于不同文件/不同章节且无未完成依赖的任务。
- 脚本必须纯标准库、<10s；测试用临时目录构造文档与源码，不依赖真实仓库。
- 提交建议：`docs(009): align api/table mappings with implementation` + `test(docs): add doc mapping checker`。
