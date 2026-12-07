# Feature Specification: 需求基线文档与实现对齐

**Feature Branch**: `013-reference-doc-alignment`

**Created**: 2026-12-07

**Status**: Draft

**Input**: User description: "按既定决议拆分：文档类缺陷（D13）另立 spec"
（来自 `specs/009-product-functional-reference/spec.md` §7.4 存储、§10.1 菜单/路由/API 映射，
以及 `specs/010-usage-metrics-contract/audit-implementation-vs-reference.md` 的 D13。）

## 背景：已确认的映射漂移

对 009 §10.1 的每条 API 做"文档路径 → 实际路由"核对，得到 4 类漂移：

| # | 文档写法 | 实际实现 | 影响 |
|---|---|---|---|
| 1 | `POST /api/model-control/import` | `POST /api/model-control/import/apply` | 按文档调用 404 |
| 2 | `/api/m7/access/*` | `/api/m7/sharing/keys`、`/api/m7/tools/search-keys/*` | 安全与共享页入口对不上 |
| 3 | `/api/plugins` | `/api/m7/plugins` | 插件页 API 前缀不符 |
| 4 | 表 `plugins`（§7.4） | 表 `plugin_records` | 数据模型描述失真 |

## User Scenarios & Testing *(mandatory)*

### User Story 1 - 按文档就能调到真实接口（Priority: P1）

作为接入方/新同事，我希望照着需求基线文档写的路径发起请求就能成功，而不是先读源码再猜路径。

**Why this priority**: 009 被声明为"spec-kit / SDD 的需求基线"；基线里的路径错了，下游所有 spec/plan 都会
继承错误。

**Independent Test**: 把 §10.1 的每条 API 路径逐条请求一次；所有列出的路径都返回非 404。

**Acceptance Scenarios**:

1. **Given** 文档列出 Provider 导入接口，**When** 按文档路径调用，**Then** 返回 2xx/4xx 业务响应，而不是 404。
2. **Given** 文档列出安全与共享接口，**When** 按文档路径调用，**Then** 命中真实路由。
3. **Given** 文档列出插件接口，**When** 按文档路径调用，**Then** 命中真实路由。
4. **Given** 文档以通配形式列出一组接口（如 `/api/m7/privacy/*`），**When** 逐条展开，**Then** 每个展开项都真实存在。

---

### User Story 2 - 文档里的表名与真实 schema 一致（Priority: P1）

作为查数据的维护者，我希望文档里的表名能直接在 SQLite 里 `SELECT`，而不是拼错表名。

**Independent Test**: 对 §7.4 列出的每张表执行一次 `SELECT count(*)`；全部成功。

**Acceptance Scenarios**:

1. **Given** 文档列出插件表名，**When** 在 `chat.db` 中查询该表，**Then** 表存在且字段与文档描述一致。
2. **Given** 文档列出某张表但实现已重命名，**When** 用户按文档查询，**Then** 不应失败（文档已更新或提供兼容视图）。

---

### User Story 3 - 文档漂移能被自动发现（Priority: P2）

作为维护者，我希望下次改路由/改表名时，CI 能直接指出文档哪一行过期，而不是等用户踩坑。

**Why this priority**: 本次 4 处漂移都是"改代码没改文档"造成的；只修一次不解决复发。

**Independent Test**: 故意把文档中的某条路径改错，运行校验；校验失败并指出具体行。

**Acceptance Scenarios**:

1. **Given** 文档列出的 API 路径与实现不一致，**When** 运行文档校验，**Then** 命令以非 0 退出并打印文档行号与不存在的路径。
2. **Given** 文档与实现一致，**When** 运行文档校验，**Then** 命令以 0 退出。
3. **Given** 文档新增了一条未实现的 API，**When** 运行校验，**Then** 校验失败（防止"先写文档后补实现"的假承诺）。

---

### User Story 4 - 文档中的口径描述与已落地契约一致（Priority: P3）

作为读文档的设计者，我希望 Token/费用/筛选这些口径描述与 010 已固化的契约完全一致，不出现"文档说 A、实现是 B"。

**Independent Test**: 逐条比对 009 §5.1/§7.6 与 `specs/010-usage-metrics-contract/contracts/usage-api.md`，差异为 0。

**Acceptance Scenarios**:

1. **Given** 010 已将"今天"改为按 `day_start` 计算，**When** 查看 009，**Then** §5.1.3 表述与之一致。
2. **Given** 010 已明确"被拒绝请求计入请求数但不计费"，**When** 查看 009，**Then** 不出现"不计入汇总"的旧表述。

---

### Edge Cases

- 文档中的路径带占位符（`{id}`、`<task_id>`）：校验需按模式匹配，不能当作字面量。
- 通配写法（`*`）：展开到实际路由集合后比对，避免"用通配掩盖缺失"。
- 外部服务路径（DeepResearch `:8441`、AgentRL `:8420`、Gateway `:3421/v1`）：不属于本服务路由，校验时跳过并标注来源。
- 文档同时记录新旧路径（迁移期）：必须标注"旧路径已废弃"，不能并列成两条可用项。
- 表名大小写/复数差异：以 schema 实际名字为准，文档不得使用近似名。

## Requirements *(mandatory)*

### Functional Requirements

**映射修正**

- **FR-001**: 009 §10.1 的每条 API MUST 对应真实存在的路由（含方法），不得出现 404 路径。
- **FR-002**: Provider 导入接口 MUST 记为 `/api/model-control/import/preview` 与 `/api/model-control/import/apply`。
- **FR-003**: 安全与共享接口 MUST 记为 `/api/m7/sharing/keys`、`/api/m7/tools/search-keys/*`（或说明其为内部前缀）。
- **FR-004**: 插件接口 MUST 记为 `/api/m7/plugins` 系列。
- **FR-005**: 009 §7.4 MUST 使用真实表名 `plugin_records`，并说明其为插件登记表。
- **FR-006**: 文档 MUST 标注每条路径所属服务（API 8400 / Gateway 3421 / DeepResearch 8441 / AgentRL 8420）。
- **FR-007**: 文档 MUST 不把已废弃路径与现行路径并列成可用项。

**防复发**

- **FR-008**: 仓库 MUST 提供一个文档映射校验命令，逐条检查 009 §10.1 的路径与实现是否一致。
- **FR-009**: 校验命令 MUST 以非 0 退出码报告不一致项，并输出文档行号与缺失路径。
- **FR-010**: 校验 MUST 支持占位符与通配写法，且对通配不做"掩盖缺失"的宽松匹配。
- **FR-011**: 校验 MUST 覆盖 §7.4 表名，比对代码中的 `CREATE TABLE IF NOT EXISTS <name>` 声明（静态扫描，不连接 `chat.db`）。
- **FR-012**: CI 或本地预提交流程 SHOULD 运行该校验；失败时阻止合并（至少给出明确提示）。

**口径同步**

- **FR-013**: 009 §5.1/§7.6 的口径描述 MUST 与 010 的契约一致，尤其是日界线、根请求、未计价与拒绝请求。
- **FR-014**: 后续任何接口路径/表名/口径变更 MUST 同步更新 009 与校验基线，视为同一变更的一部分。

### Key Entities

- **文档映射条目**：菜单、页面路由、API 路径（可通配）、所属服务。
- **实现路由**：方法 + 路径 + 挂载前缀。
- **数据库表**：真实表名、用途、关键字段。
- **校验报告**：文档行号、文档写法、缺失原因。

## Success Criteria *(mandatory)*

### Measurable Outcomes

- **SC-001**: 009 §10.1 列出的 API 路径可访问率 100%（逐条请求不出现 404）。
- **SC-002**: §7.4 列出的表在代码的建表声明中存在率 100%（静态校验通过）。
- **SC-003**: 故意引入一条错误路径时，校验命令 100% 报错并以非 0 退出，且定位到具体行号。
- **SC-004**: 文档与实现的口径差异条数为 0（日界线、根请求、未计价、拒绝请求四项逐一核对）。
- **SC-005**: 校验命令在 CI 中运行时间 < 10s（仅静态扫描源码与文档，无网络、无数据库连接）。

## Assumptions

- **基线来源**：以 009 当前版本的 §10.1 与 §7.4 为被校验对象；010 的契约文件为口径基准。
- **校验形式**：静态解析文档表格 + 扫描路由装饰器与 `CREATE TABLE IF NOT EXISTS` 声明；不启动服务、不连接 `chat.db`（CI 与开发机都无需数据文件）。
- **不在范围**：不重构 API 前缀、不为旧路径增加兼容别名（文档改为现状即可）。
- **协同**：§6 设置清单的修订与 `012-settings-hygiene` 同步进行，避免两次改同一段。
- **回归承载**：校验命令自身必须有测试（正确文档通过、错误文档失败）。
- **CI 接入**：本特性只交付可运行的校验命令与其测试；把命令挂到 PR 流水线（FR-012）作为后续独立任务，不纳入本次验收。
