# OpenTalos 产品功能与实现参考

**状态**：Current Product Reference  
**用途**：作为 spec-kit / SDD 的需求基线，描述当前已实现的产品菜单、子功能、指标口径、技术实现和验收边界。  
**产品形态**：本地优先的 Provider Hub + 多 Agent 客户端 + 观测台。  
**技术栈**：Next.js + FastAPI + SQLite + 本地 Gateway + pywebview 桌面壳。  
**维护规则**：任何 API 路径 / 表名 / 指标口径变更，必须在同一次提交里更新本文件，并运行
`.venv/bin/python scripts/check_doc_mappings.py` 通过（§10.1 与 §7.4 由脚本校验）。

---

## 1. 产品定位

OpenTalos 解决三件事：

1. 把本机所有模型 Provider、API Key、订阅登录集中到一个控制面。
2. 通过本地 Gateway 统一服务 OpenTalos Chat、Codex、Claude Code、Pi、DeepSeek Harness、WorkBuddy 等 Agent。
3. 统一统计 Gateway 调用和本地 Agent 会话日志，提供请求、会话、上下文、配额、成本、运行 trace 的可观测性。

### 1.1 核心原则

- **Provider 控制面唯一来源**：模型、账号、密钥、路由、价格都在 OpenTalos 控制面维护。
- **账本唯一来源**：用量和费用以 Gateway 账本 `gateway_requests` 为准；运行 trace 不作为账单。
- **本地优先**：数据、密钥、会话解析、隐私脱敏尽量在本机完成。
- **功能必须可用**：不保留空壳设置；没有数据时必须解释原因。
- **默认自动刷新**：用量页右上角刷新频率作用于概览、请求、会话、上下文四个标签。

### 1.2 系统端口

| 服务 | 默认地址 | 作用 |
|---|---|---|
| Web | `127.0.0.1:3010` | Next.js UI |
| API | `127.0.0.1:8400` | 控制面、任务、会话、观测 API |
| Gateway | `127.0.0.1:3421/v1` | OpenAI 兼容本地网关 |
| DeepResearch | `127.0.0.1:8441` | 独立研究服务 |
| AgentRL | `127.0.0.1:8420` | 独立训练服务 |

---

## 2. 左侧栏信息架构

```text
使用
  对话
  Agent
  订阅
  会话
  资源库

工作台
  DeepResearch
  AgentRL
  Agent 评估

观测
  用量
  运行记录

设置（左下角）
```

设置内部再分：

```text
常规 / 额度 / 网络与共享 / 模型 / 隐私 / 可观测性 / 同步与备份 / 关于
```

模型和隐私设置下还包含独立子页面：

```text
供应商 / Provider 导入 / 路由 / 路由组 / 网关
隐私与脱敏 / 安全与共享
```

---

# 3. 使用

## 3.1 对话

### 3.1.1 菜单作用

运行 OpenTalos 内置 ReAct Agent，完成多轮对话、工具调用、文件操作、联网搜索、MCP 工具和任务执行。

### 3.1.2 子功能

| 功能 | 说明 |
|---|---|
| 新建任务 | 创建独立任务会话，进入 `/t/<task_id>` |
| 发送消息 | 通过本地 Gateway 调用当前默认 Chat 模型 |
| 流式回复 | SSE 流式输出文本、推理、工具调用和状态 |
| 停止 | 中断当前 Agent 执行并持久化停止标记 |
| Steering | 运行中追加用户指令，影响下一次工具轮 |
| 工具调用 | Bash、读写文件、搜索、MCP、图像、WebFetch 等 |
| 审批 | 副作用工具按策略要求用户确认 |
| 附件/图片 | 支持图片输入与媒体生成结果展示 |
| 后续问题 | 回复完成后生成可点击的 follow-up suggestions |
| 上下文压缩 | 超过阈值后压缩历史，保留摘要检查点 |
| 项目分组 | 任务可归入项目文件夹，在侧栏按项目展示 |
| 任务操作 | 置顶、收藏、重命名、归档、删除 |
| 会话恢复 | 刷新或重启后从 SQLite 恢复消息和运行状态 |

### 3.1.3 指标/状态

- 消息角色：`user` / `assistant` / `tool` / `stopped` / `summary`。
- 任务状态：运行中、完成、失败、已取消。
- Token/成本：由 Gateway 账本统计，不在对话页重复计算。
- trace：`<data>/traces/run-*.jsonl` 与 HTML 报告，仅用于诊断。

### 3.1.4 实现技术点

- `ChatRuntime` + `ReActAgent` + `EventToolRegistry`。
- 模型调用：`ModelClient` 指向本地 Gateway，默认模型来自控制面。
- 流式协议：FastAPI SSE；事件包括 token、reasoning、tool、done、error。
- 会话存储：`tasks`、`messages`、`session_events`、`session_turns`。
- 工具审批：`_pending_approvals`，超时自动拒绝。
- 运行 trace：`RunRecorder` 写入 JSONL/HTML。
- 相关 API：`/api/tasks`、`/api/tasks/{id}/messages`、`/api/tasks/{id}/stop`、`/api/tasks/{id}/steer`、`/api/runs`。

### 3.1.5 Spec-kit 需求建议

```text
FR-CHAT-001 用户可创建独立任务并通过本地 Gateway 流式对话。
FR-CHAT-002 侧栏任务列表支持置顶、收藏、项目分组、归档与删除。
FR-CHAT-003 运行中可停止；停止后已生成内容必须持久化。
FR-CHAT-004 工具调用必须经过能力策略；需审批的工具不得静默执行。
FR-CHAT-005 刷新页面后任务消息、摘要和运行状态可恢复。
```

---

## 3.2 Agent

### 3.2.1 菜单作用

管理 OpenTalos 自建 Agent 和本机外部 Agent 平台配置。

### 3.2.2 子功能

| 功能 | 说明 |
|---|---|
| Quick Start | 选择 OpenTalos 内置 Agent 或外部 Agent 快速开始 |
| 创建自建 Agent | 输入自然语言描述，生成 Agent 配置 |
| Agent 列表 | 展示名称、描述、使用入口、删除 |
| 外部 Agent 平台 | 发现/配置 Codex、Claude Code、Pi、DSH 等 |
| 平台资源 | 指令、技能、MCP、子代理、命令、插件、环境变量 |
| 能力策略 | 每个 Session 可限制工具能力并记录拒绝审计 |
| Supervisor | 外部 Agent 进程/PTY 生命周期管理 |
| 外部配置事务 | 修改前备份，失败回滚，版本探测 |

### 3.2.3 实现技术点

- `apps/web/app/agents/page.tsx`、`AgentPlatformPanel`、`AgentQuickStart`。
- `packages/agent_platform`：catalog、discovery、service、sessions、session_usage、session_metadata。
- `packages/agent_runtime`：Session ledger、capability、supervisor、PTY、external_agents。
- 自建 Agent 通过模型生成配置，保存到 `agents` / `agent_platform_*`。
- 外部资源写入厂商配置文件；变更使用事务和备份。

### 3.2.4 Spec-kit 需求建议

```text
FR-AGENT-001 用户可用自然语言创建并立即使用自建 Agent。
FR-AGENT-002 Agent 页面必须展示本机可发现的外部 Agent。
FR-AGENT-003 外部 Agent 配置修改必须具备备份/回滚语义。
FR-AGENT-004 Session 工具能力由策略控制，拒绝必须可审计。
```

---

## 3.3 订阅

### 3.3.1 菜单作用

把 Claude、ChatGPT、Copilot、Gemini、Grok 等订阅/OAuth 登录账号汇入可复用账号池。

### 3.3.2 子功能

| 功能 | 说明 |
|---|---|
| OAuth 登录 | Codex/Copilot device flow；Google PKCE；Claude/Grok CLI 登录 |
| 账号池 | 按 Provider 分组展示账号、模型、登录状态 |
| Warm-up | 每日/重置前预热订阅账号 |
| 模型声明 | 展示账号可用模型 |
| 凭证存储 | 0600 权限保存到 `<data>/subscription-credentials/` |
| 取消登录 | 取消 device/PKCE/回调流程 |

### 3.3.3 指标

- 订阅账号数。
- 已登录账号数（可参与路由）。
- Warm-up 数。
- 账号声明模型数。

### 3.3.4 实现技术点

- `apps/web/app/subscriptions/page.tsx`。
- `packages/subscriptions/oauth.py`、`service.py`、`store`。
- API：`/api/m7/subscriptions/oauth/start|{id}|complete|cancel`。
- OAuth 本地回调：`127.0.0.1:8765`。
- 后台 `_warmup_loop` 执行到期预热。

### 3.3.5 Spec-kit 需求建议

```text
FR-SUB-001 用户可通过 OAuth/CLI 登录把订阅账号加入账号池。
FR-SUB-002 凭证不得进入日志、CSV、API 明文响应。
FR-SUB-003 订阅账号可被 Gateway 路由，并可按健康状态跳过。
```

---

## 3.4 会话

### 3.4.1 菜单作用

浏览和继续本机 Agent 自己的历史会话，不依赖 OpenTalos 任务表。

### 3.4.2 支持来源

| 来源 | 路径 | 说明 |
|---|---|---|
| Codex | `~/.codex/sessions`、`archived_sessions` | JSONL rollout |
| Claude Code | `~/.claude/projects` | 含 subagents |
| Pi | `~/.pi/agent/sessions` | JSONL |
| DeepSeek Harness | `~/.dsh/sessions/**/session.v4.jsonl.zstd` | zstd 压缩 |
| WorkBuddy | `~/.workbuddy/projects` | JSONL |

### 3.4.3 子功能

| 功能 | 说明 |
|---|---|
| 来源标签 | Codex / Claude Code / Pi / DeepSeek Harness / WorkBuddy 计数 |
| 搜索 | 按标题、预览、目录、模型、Agent 搜索 |
| 会话列表 | 标题、预览、目录、相对时间、轮数、Token（账本 `input+output`，无记录显示“未知”，不显示 0） |
| 详情 | 消息内容、模型、Token、工具调用 |
| 继续 | 生成/复制 `cd <cwd> && <agent> resume <id>`；Codex / Claude Code / Pi 已支持（Pi 用 `--session`）；DSH / WorkBuddy 暂不支持一键继续 |
| 子代理 | 识别并显示子代理数量 |
| 缓存索引 | 列表读取持久化 metadata snapshot，详情按需解析 |

### 3.4.4 指标口径

- 会话数：会话文件数（Claude 含 subagent 文件；列表可按来源筛选）。
- 轮数：用户消息数。
- Token：会话文件中的 usage 汇总；用于列表展示。
- 相对时间：文件更新时间/最后消息时间。
- 列表性能：`/api/local-sessions` 从 metadata cache 返回；详情 `/api/local-sessions/{source}/{id}` 才读取完整日志。

### 3.4.5 实现技术点

- `LocalSessionService`：`list_sessions_fast`、`get_session`、各来源 parser。
- `SessionMetadataScanner`：统一索引，持久化 `~/.cache/opentalos/session-metadata.json`。
- `SessionUsageScanner`：把会话调用导入 Gateway 账本。
- DSH 使用 `zstandard` 解压。
- 详情 API：`/api/local-sessions`、`/api/local-sessions/{source}/{session_id}`。

### 3.4.6 Spec-kit 需求建议

```text
FR-CONV-001 自动发现本机 Codex/Claude/Pi/DSH/WorkBuddy 会话。
FR-CONV-002 会话列表必须快速返回，不得因全量解析大日志阻塞。
FR-CONV-003 会话详情必须支持恢复命令复制。
FR-CONV-004 压缩/损坏/无 usage 的日志不得导致页面崩溃。
```

---

## 3.5 资源库

### 3.5.1 菜单作用

统一管理 Agent、指令、记忆、MCP、技能、插件和专属资源。

### 3.5.2 子功能

| 模块 | 说明 |
|---|---|
| 所有智能体 | 资源库中的 Agent 资源 |
| 指令 | 指令/提示词资源与顺序 |
| 记忆 | 添加、搜索、删除、遗忘策略、相似记忆合并 |
| MCP | Server 列表、常用 MCP、添加连接、删除 |
| 技能 | 技能目录、搜索、安装/移除 |
| OpenTalos 插件 | Provider / Middleware / UI 插件安装、校验、启停 |
| 专属资源 | 按 Agent 类型管理资源、排序、删除 |
| 备份与恢复 | 资源库备份、导入、恢复 |

### 3.5.3 实现技术点

- `apps/web/app/resources/page.tsx`、`skills`、`mcp`、`memory`、`plugins`。
- `packages/skill`、`packages/mcpclient`、`packages/memory`、`packages/plugin_platform`。
- 资源文件落到 Agent 配置目录或 OpenTalos 数据目录。
- 相关 API：`/api/skills`、`/api/mcp/servers`、`/api/memories`、`/api/plugins`、`/api/agent-platform/...`。

### 3.5.4 Spec-kit 需求建议

```text
FR-RES-001 资源库必须能发现并管理本机 Agent 的四类资源。
FR-RES-002 MCP/插件安装必须可校验、可删除。
FR-RES-003 记忆合并/遗忘必须显式确认。
```

---

# 4. 工作台

## 4.1 DeepResearch

### 作用

独立研究服务，输入主题后执行检索、阅读、归纳，生成研究报告并保存历史记录。

### 子功能/指标

- 研究主题输入。
- 研究记录：主题、状态、时间、报告入口、删除。
- 运行进度、来源、报告。
- Token/成本作为研究服务诊断，不进入 Gateway 账本。

### 技术点

- Web：`apps/web/app/deepresearch/page.tsx`。
- 服务：独立 DeepResearch 服务 `:8441`，`NEXT_PUBLIC_DEEPRESEARCH_URL`。
- 数据与 OpenTalos 主库分离。

### 需求建议

```text
FR-DR-001 用户可创建研究任务并查看进度。
FR-DR-002 研究记录可查看报告、删除。
```

## 4.2 AgentRL

### 作用

配置并运行 Agent 强化学习/训练实验，查看训练记录。

### 子功能/指标

- 训练配置。
- 训练记录：时间、状态、指标、日志入口、删除。
- 训练 Token/奖励/步数等属于训练服务。

### 技术点

- Web：`apps/web/app/agentrl/page.tsx`。
- 服务：独立 AgentRL 服务 `:8420`。
- `NEXT_PUBLIC_AGENTRL_UNSUPPORTED` 可标记不可用。

```text
FR-RL-001 用户可提交训练配置并查看记录。
FR-RL-002 训练服务不可用时必须明确提示。
```

## 4.3 Agent 评估

### 作用

管理评估用例，运行 Agent 评估，查看历史结果。

### 子功能/指标

- 测试用例：名称、任务指令、参考答案、选择、删除。
- 运行评估。
- 历史记录：状态、通过率、Token、耗时、成本、删除。

### 技术点

- Web：`apps/web/app/eval/page.tsx`。
- API：`/api/eval/cases`、`/api/eval/runs`。
- 评估执行由 `ChatRuntime`/评估 runner 完成。

```text
FR-EVAL-001 用户可维护用例并选择运行。
FR-EVAL-002 评估记录必须保留结果、Token 与耗时。
```

---

# 5. 观测

## 5.1 用量

### 5.1.1 菜单作用

统一观测 Gateway 调用 + 本地 Agent 会话日志，展示 Token、缓存、费用、请求、会话、上下文和配额。

### 5.1.2 全局刷新

- 右上角刷新按钮：立即刷新当前标签。
- 刷新周期：5s / 10s / 30s / 1m / 5m / 15m / 30m / 关闭。
- 仅当前标签页请求数据，非当前标签不重复拉取。
- 页面显示最后更新时间。

### 5.1.3 数据来源

| 来源 | 写入方式 | 说明 |
|---|---|---|
| Gateway | `gateway_requests.source='gateway'` | 所有经过本地 Gateway 的调用 |
| Session | `gateway_requests.source='session'` | 从 Codex/Claude/Pi/DSH/WorkBuddy 日志导入 |
| Runtime trace | `<data>/traces` | 只用于运行诊断，不作为账单 |
| Quota | `quota_snapshots` | Provider 余额/额度快照 |

#### 请求行唯一规则

- 用量/请求页按根请求统计：`parent_request_id IS NULL`。
- 重试 attempt 作为子行记录，带 `parent_request_id`、`attempt`、`billable=0`（失败尝试）。
- 本地拒绝/策略拒绝可记录，但标记 `billable=0`，不计入有效成本。

#### Token 口径

```text
input_tokens      = 未命中缓存的输入 Token
output_tokens     = 输出 Token
cached_tokens     = 缓存读取 Token
cache_write_tokens= 缓存写入 Token
total_tokens      = input + output + cached + cache_write
```

- 会话/请求明细的“输入”不包含缓存读取。
- 请求页顶部 Token = 四项合计（含缓存）。
- 会话页 Token 排行默认 = input + output（不含缓存），缓存单列。
- 缓存命中率 = `cached / (input + cached) × 100%`。

#### 费用口径

- 优先使用 Settings → 模型 → 自定义模型价格。
- 无自定义价格时使用内置估算价表。
- 会话日志导入后自动重算费用。
- 修改价格或币种后强制重算历史费用。
- 无价格模型显示 `未计价`，不得显示成 0 元已计价。

#### 时间口径

- UI 时间范围使用本地时间。
- 今天 = 最近一次「一天从几点开始」（`day_start`，默认 00:00）起；告警日边界使用同一设置。
- 7/30/90 天 = 覆盖对应自然日数，起点为（今天 - (N-1) 天）的 `day_start` 时刻，不是“当前时刻往前推 N×24h”。
- 24h 是唯一例外：按当前时刻往前推 24 小时滚动。
- 会话活动时长：同一会话相邻请求间隔 ≤ 5 分钟才计入活跃；否则视为空闲。

### 5.1.4 概览

| 卡片/区域 | 说明 | 口径 |
|---|---|---|
| 总请求 | 根请求数（含失败根请求） | `parent_request_id IS NULL`，不按 status 过滤 |
| Gateway Token | 总 Token | input+output+cached+cache_write |
| Provider 数量 | 有调用的 Provider 数 | 按 provider 去重 |
| 估算成本 | 总费用 | Gateway/会话计价结果 |
| 配额余额 | 当前额度快照 | 只显示 remaining + unit |
| 配额历史 | 最近历史快照 | 每页 5 条，分页 |
| 用量告警 | 阈值告警 | 日费用/日 Token/剩余额度百分比 |

### 5.1.5 请求

| 功能/卡片 | 说明 |
|---|---|
| 时间范围 | 今天 / 24h / 7d / 30d / 全部 / 自定义 |
| 状态 | 全部 / 失败 / 重试后成功 |
| Agent | 按 `client_name` 过滤 |
| 模型 | 按 `model_resolved` 过滤 |
| 汇总条 | Token / 请求 / 费用 / 缓存命中率 / 输出速度 |
| 趋势图 | Token/费用/请求/速度/流量；柱/线；模型/模型·供应商/供应商/Agent 拆分 |
| 53 周热力图 | Token/请求/费用；hover 显示日期、Token、请求、费用 |
| 来源卡 | 全部请求 / 经过 Gateway / 不经过 Gateway |
| Provider/客户端 | 当前筛选范围内聚合 |
| 明细表 | 时间、Agent、请求模型、供应商·账号、实际模型、推理强度、输入/输出、缓存写/读、命中率、费用、首字耗时、耗时、速度、状态（无独立“发送模型”列） |
| 表格缩放 | 随窗口宽度自动等比缩放 |
| CSV | 导出当前筛选范围全部匹配行，不跳转页面；桌面使用原生保存对话框 |

指标说明：

```text
输出速度 = gateway 输出 Token / gateway 耗时（仅 Gateway 且非 0 耗时）
首字耗时 = Gateway 流式首块时间；会话日志无该字段时显示“未记录”
推理强度 = 请求指定 effort；未指定显示“默认”
```

### 5.1.6 会话

| 功能/卡片 | 说明 |
|---|---|
| 时间范围 | 今天 / 7d / 30d / 90d / 全部 |
| Agent/模型/文件夹 | 过滤会话统计 |
| 搜索 | 只搜索最近会话列表 |
| 会话说 | 会话数、Token 中位/p90 |
| Token | 可切换含/不含缓存 |
| 费用 | 当前范围费用，未计价模型提示 |
| 缓存读取 | 缓存总量 + 命中率 |
| 活跃时长 | 相邻请求 ≤5 分钟累计 |
| 项目 | 项目数 + 最大项目占比 |
| 每日趋势 | Token/输出/消息/会话/费用/活跃 |
| 项目/模型排行 | 点击整行过滤；hover 提示“点击只看这一项” |
| 周几×小时热力图 | 最忙时段、Token 深浅 |
| 最耗会话 | Token/费用/活跃排序，展开详情 |
| 会话形态 | 消息数/时长/工具调用分桶 |
| 常用 Skills | 调用数、会话数、Agent、项目 |
| 最近会话 | 按文件夹分组，展开详情/继续命令复制 |
| Tool 使用 | 调用数、会话数、占比、每周趋势 |

### 5.1.7 上下文

| 卡片/区域 | 说明 |
|---|---|
| 时间范围 | 今天 / 7d / 30d |
| 为你调优 | 按 Agent 的上下文/缓存/压缩建议 |
| Claude Code | 提示缓存命中率、调用数 |
| Codex/Pi/DSH | 平均/峰值上下文、压缩次数、压缩阈值 |
| 经过 Gateway 的 | 模型/账号/请求/平均输入/上下文窗口/占用 |
| 提示词空状态 | 明确说明 OpenTalos 不保存提示词正文 |

上下文口径：

```text
单次上下文 = input_tokens + cached_tokens
平均/峰值按时间范围内 session 根请求统计
压缩次数来自会话日志 compaction/compacted 事件
```

### 5.1.8 配额/告警

- 配额余额：账号、窗口、余额、重置时间、读取时间。
- 配额历史：每页 5 行；余额只显示金额+单位。
- 用量告警在此处配置并查看：阈值、Webhook、通知渠道、重置提醒、任务完成提醒，以及触发记录与确认；
  设置里不再重复提供额度/告警控制。
- 配额刷新（自动方式、间隔、立即刷新）也在这里，设置页不再提供。

### 5.1.9 实现技术点

- 账本：`packages/gateway/request_log.py`，统一 SQLite `gateway_requests`。
- 会话导入：`SessionUsageScanner` → `import_session_usage` → `reprice_usage`。
- 元数据：`SessionMetadataScanner` → 持久化 snapshot。
- 报表 API：`/api/model-control/usage/report`、`/usage/requests`、`/usage/sessions`、`/usage/context`、`/usage.csv`。
- 桌面 CSV：`apps/desktop/bridge.py` 原生保存。
- 指标口径变更必须同步 API、前端和导出。

### 5.1.10 Spec-kit 需求建议

```text
FR-USAGE-001 用量必须同时统计 Gateway 和本地 Agent 会话。
FR-USAGE-002 请求页筛选必须同时作用于列表、汇总、图表和 CSV。
FR-USAGE-003 Token 口径必须区分未缓存输入/输出/缓存读/缓存写。
FR-USAGE-004 费用必须可由用户价格覆盖，未计价必须显式提示。
FR-USAGE-005 会话页必须按项目/模型筛选并支持整行点击。
FR-USAGE-006 上下文页不得保存或展示提示词正文。
FR-USAGE-007 刷新周期必须作用于当前用量标签页。
```

---

## 5.2 运行记录

### 菜单作用

查看 OpenTalos Agent 执行 trace，用于排查步骤、工具调用、耗时。

### 子功能/指标

| 字段 | 说明 |
|---|---|
| 状态 | completed / failed / cancelled |
| Agent | 执行 Agent 名称/类型 |
| 任务 | 关联 task，可跳转；任务删除显示已删除 |
| 开始时间 | trace 开始时间 |
| 耗时 | duration |
| Token | trace 诊断 Token |
| 报告 | HTML 报告新窗口打开 |
| 删除 | 删除 trace 文件和记录 |

### 口径

- 运行记录 Token/成本 **不是账单**。
- 账单以“用量”Gateway 账本为准。
- trace 来源：`<data>/traces/run-*.jsonl` + `.html`。

### 技术点

- `apps/api/main.py` `/api/runs`、`/api/runs/{session_id}/report`、`DELETE /api/runs/{session_id}`。
- `RunRecorder` 写 trace。

```text
FR-RUNS-001 运行记录必须明确标注“不作为账单”。
FR-RUNS-002 报告可查看，记录可删除。
```

---

# 6. 设置

设置以弹窗形式从左侧栏打开，分为 8 个标签。

## 6.1 常规

- 界面语言：简体中文 / English（语言选项本身不翻译）。
- 主题：跟随系统/浅色/深色。
- 强调色。
- 字号。
- 减少动画。
- 对比度。
- 背景图片 URL。
- 界面字体、代码字体（带预览）。
- 侧栏：显示项目分组、供应商搜索。
- 托盘：显示额度、显示金额、刷新间隔。
- 额度显示、一天开始时间、数字单位。
- 配额自动刷新方式/间隔。
- 代理（全局）。

> 设置共 21 个键（`SETTINGS_SPEC`），每个键都有控件且至少一个消费点。托盘 Logo、开机启动、
> 快捷键、自动更新、云同步等桌面能力**未实现**，因此不提供对应设置项。币种在「模型价格」页维护，
> 不属于应用设置。

## 6.2 额度

本标签只保留**显示口径**，额度控制（配额读取与告警）在「用量 → 概览」：

- 菜单栏/托盘显示额度、显示金额、菜单栏刷新间隔。
- 额度显示（有上限的套餐窗口显示已用/剩余；Provider 余额始终显示余额）。
- 币种（价格在模型价格页维护）。
- 一天从几点开始、数字单位。
- 配额自动刷新方式/间隔、立即刷新、用量告警阈值与通知渠道：见 §5.1.8。

## 6.3 网络与共享

- 全局代理、插件代理、更新代理。
- 命名代理。
- Gateway 共享/访问控制（子页面 `/gateway`、`/security`）。

## 6.4 模型

- 默认 Chat 模型。
- 模型价格与币种。
- 图片模型 / 搜索模型：**暂无**独立路由，因此不提供设置（避免空壳）。
- 禁用模型 glob。
- Provider 账号、模型发现、健康检查（`/providers`）。
- Provider 导入（`/providers/import`）。
- 路由与路由组（`/routing`、`/routing-groups`）。
- Gateway（`/gateway`）。

## 6.5 隐私

- 隐私脱敏开关、规则、占位符、审计。
- 本地 PII 处理。
- 安全与共享（`/security`）。

## 6.6 可观测性

- OTLP endpoint、headers、批量导出、增量导出。
- 用量告警 webhook/渠道。
- 观测数据不包含提示词正文。

## 6.7 同步与备份

当前已实现：

- 设置 JSON 导出
- 设置 JSON 导入
- 恢复默认设置
- Agent 与资源备份入口（跳转资源库、供应商、Agent）

当前未实现：

- WebDAV / S3 / GitHub 自动同步
- 云端版本化备份
- 自动定时备份任务

因此该标签当前定位为“本地设置备份 + 资源备份入口”，不是完整云同步。

## 6.8 关于

- 版本、构建、数据 schema。
- 更新检查、下载、重启安装。
- 数据目录、Gateway 地址等运行信息。

### 设置技术点

- `packages/model_platform/app_settings.py`。
- `apps/api/settings_routes.py`：`/api/settings`、reset、export、import、proxy-test。
- 自动保存：500ms debounce，无保存按钮。
- 外观：CSS 变量 `--ui-font`、`--code-font`、`--wallpaper-image`、`--color-accent`、`contrast-more`。
- 设置必须实际生效；不能实现的设置不得保留空壳。

```text
FR-SET-001 设置自动保存并可恢复默认。
FR-SET-002 语言切换可逆，语言选项不翻译。
FR-SET-003 设置项必须有实际后端消费点。
```

---

# 7. 技术架构参考

## 7.1 前端

```text
Next.js App Router
React Client Components
Tailwind + CSS variables
ManagementPageHeader / MetricCard / EmptyState
SettingsDialog + portal
useLocalizedDom 运行时 DOM 本地化
```

## 7.2 API

```text
FastAPI
SQLite WAL
SSE 聊天流
Pydantic 请求模型
后台任务：配额、告警、OTLP、warmup、session usage/metadata
```

## 7.3 Gateway

```text
OpenAI Chat Completions / Responses / Anthropic / Gemini 入口
协议转换
Provider 路由/重试/failover
会话粘性/路由组
隐私脱敏中间件
请求账本 + 成本 + 尝试审计
```

## 7.4 存储

`<data>/chat.db` 主要表：

```text
tasks / messages / projects
gateway_requests
control_provider_accounts / control_models / control_model_prices / control_settings
agent_sessions / session_events / session_turns / session_usage
agent_runs / agent_platform_*
subscription_accounts / subscription_warmups
quota_snapshots / usage_alerts / usage_alert_settings
privacy_* / gateway_keys / gateway_key_usage / gateway_key_audit
mcp_servers / memories / plugin_records
agents / eval_runs / media_jobs / provider_configs / control_profiles
otlp_settings / search_api_keys / gateway_sharing_config
gateway_active_reservations / routing_groups / routing_group_members
routing_state / routing_session_bindings / session_capability_policies
usage_hourly / usage_session_hourly / usage_session_model_daily
usage_rollup_state / usage_meta
```

会话外部缓存：

```text
~/.cache/opentalos/session-metadata.json
```

## 7.5 会话采集

| 采集器 | 输出 | 用途 |
|---|---|---|
| `SessionUsageScanner` | `gateway_requests(source='session')` | 用量/请求/会话/成本 |
| `SessionMetadataScanner` | metadata snapshot | 会话标题、项目、工具、Skills、容量 |
| `LocalSessionService` | 会话列表/详情 | 左侧“会话”页 |
| `RunRecorder` | trace JSONL/HTML | 运行记录 |

## 7.6 关键口径契约

任何改动必须保持：

1. `input_tokens` 不包含缓存读取。
2. `total_tokens = input + output + cached + cache_write`。
3. 请求页根请求按 `parent_request_id IS NULL`。
4. 会话活动时间按 5 分钟空闲阈值。
5. CSV 导出必须与当前筛选条件一致且不离开应用。
6. 运行 trace Token 不能作为 Provider 账单。
7. 无价格模型必须标记未计价（`cost_usd = NULL`），拒绝请求不计费但计入请求数。
8. 53 周热力图的时间轴固定为最近 370 天，不受时间范围裁剪，但必须服从状态/Agent/模型/搜索筛选。
9. 日界线由「一天从几点开始」（`day_start`）决定，24h 滚动窗口是唯一例外。

---

# 8. 已知边界

- 提示词正文不落盘；上下文页只能展示占用和压缩统计。
- 会话日志通常没有首字耗时；显示“未记录”。
- 部分旧 Codex 日志没有逐请求耗时；活跃时长采用 5 分钟间隔估算。
- 费用是估算/自定义价格结果，不等于 Provider 实际账单。
- 外部 Agent 的云端/远端用量若没有本地日志，不会自动出现。
- 隐私脱敏只覆盖经过 OpenTalos Gateway 的请求。

---

# 9. Spec-kit 使用建议

后续新功能建议按以下顺序写：

```text
1. spec.md：用户故事 + 菜单归属 + 指标口径 + 验收标准
2. plan.md：数据来源、API、存储、前端组件
3. data-model.md：新增表/字段/迁移
4. contracts/：API 请求响应与错误
5. tasks.md：可独立验收的小任务
```

每个需求至少写明：

- 属于哪个左侧菜单/子标签。
- 数据来自 Gateway 账本还是会话日志。
- 指标分子/分母/时间边界。
- 空状态/无数据/未计价时显示什么。
- 是否需要 CSV/导出/自动刷新。
- 是否影响隐私和提示词内容。

---

**文档基线**：OpenTalos `main` 分支当前实现（2026-12-07）。  
**维护规则**：菜单、指标口径、API 或存储变更时同步更新本文档。

---

# 10. 菜单、路由与 API 映射

## 10.1 左侧栏

| 菜单 | 路由 | 主要 API / 服务 |
|---|---|---|
| 对话 | `/`、`/t/<task_id>` | `/api/tasks`、`/api/tasks/{id}/messages`、`/api/tasks/{id}/stop`、`/api/tasks/{id}/steer`（API 8400） |
| Agent | `/agents` | `/api/agents`、`/api/agent-platform/*`（API 8400）、外部 Agent supervisor |
| 订阅 | `/subscriptions` | `/api/m7/subscriptions/*`、OAuth start/complete/cancel（API 8400） |
| 会话 | `/conversations` | `/api/local-sessions`、`/api/local-sessions/{source}/{id}`（API 8400） |
| 资源库 | `/resources`、`/skills`、`/mcp`、`/memory`、`/plugins` | `/api/skills`、`/api/mcp/servers`、`/api/memories`、`/api/m7/plugins`（API 8400） |
| DeepResearch | `/deepresearch` | DeepResearch 独立服务 `:8441`（DeepResearch 8441） |
| AgentRL | `/agentrl` | AgentRL 独立服务 `:8420`（AgentRL 8420） |
| Agent 评估 | `/eval` | `/api/eval/cases`、`/api/eval/runs`（API 8400） |
| 用量 | `/usage` | `/api/model-control/usage*`、`/api/model-control/quotas*`（API 8400） |
| 运行记录 | `/runs` | `/api/runs`、`/api/runs/{session_id}/report`（API 8400） |
| 设置 | `/settings` | `/api/settings`、`/api/model-control/*`、`/api/release/*`（API 8400） |
| 供应商 | `/providers` | `/api/model-control/accounts`、`/api/model-control/models`、`/api/model-control/accounts/{id}/discover`（API 8400） |
| Provider 导入 | `/providers/import` | `/api/model-control/import/preview`、`/api/model-control/import/apply`（API 8400） |
| 路由 | `/routing` | `/api/model-control/routing*`（API 8400） |
| 路由组 | `/routing-groups` | `/api/model-control/routing-groups`（API 8400） |
| 网关 | `/gateway` | Gateway `:3421/health`、`:3421/usage`、`:3421/v1`（Gateway 3421） |
| 隐私与脱敏 | `/privacy` | `/api/m7/privacy/*`（API 8400） |
| 安全与共享 | `/security` | `/api/m7/sharing/*`、`/api/m7/tools/search-keys/*`、Gateway keys（API 8400） |
| Quick Panel | `/quick` | 桌面托盘 / 快捷面板接口（API 8400，如已启用） |

## 10.2 用量 API 契约

```text
GET /api/model-control/usage
  账本总览：accounts / providers / clients / contexts

GET /api/model-control/usage/report
  start, end, status, agent, model
  → summary / hourly / daily / heatmap / hourly_series / daily_series
    / breakdown / filters

GET /api/model-control/usage/requests
  start, end, status, agent, model, search, limit, offset
  → requests / total / summary

GET /api/model-control/usage/sessions
  start, end, agent, model, project, search, limit, offset
  → summary / filters / daily / hourly / models / projects / sessions
    / shape / skills / tools / tool_series / metadata_ready

GET /api/model-control/usage/context
  start, end
  → agents / gateway_contexts / prompts_available

GET /api/model-control/usage.csv
  start, end, status, agent, model, provider, account_name, client_name
  → 当前筛选范围 CSV，纯文本响应
```

### 10.3 指标测试固定样例

新增/修改指标时必须至少覆盖：

```text
Token：
  input=100, output=50, cached=1000, cache_write=20
  total = 1170

缓存命中率：
  cached / (input + cached) = 1000 / 1100

费用：
  custom price 优先；无 custom 时使用默认估值；
  无价格模型不能显示为已计价 0。

会话活跃：
  requests at 00:00, 00:03, 00:20
  active = 3min，20min 间隔不计入。

筛选：
  同一请求在 time/status/agent/model 任一不匹配时不得进入列表、
  汇总、图表、CSV。
  例外：53 周热力图时间轴固定最近 370 天，不受 time 裁剪，
  但仍服从 status/agent/model/search。

根请求与未计价：
  attempt 子行不计入请求数、汇总、图表、CSV。
  billable=0 的拒绝行计入请求数，但 cost=null 且不计为未计价。
  无价格模型的 cost 必须为 null（未计价），不得写 0。
```

---

# 11. Spec-kit 任务拆解模板

每个新功能建议生成以下文件：

```text
specs/<id>-<name>/
  spec.md        用户故事、菜单归属、指标口径、验收标准
  plan.md        技术方案、API、存储、前端组件、性能预算
  data-model.md  表/字段/迁移/索引
  contracts/     API request/response/error
  tasks.md       可独立验收的任务
  quickstart.md  手工验证步骤
```

## 11.1 需求条目模板

```text
### FR-<DOMAIN>-<NNN> <标题>

用户故事：
  作为 <角色>，我希望 <行为>，以便 <价值>。

入口：
  左侧菜单 / 子标签 / 卡片 / 详情弹窗。

数据来源：
  Gateway 账本 / 会话日志 / quota_snapshots / trace / 设置。

指标口径：
  分子、分母、时间边界、缓存是否计入、空值处理。

验收：
  - 正常数据
  - 空数据
  - 失败数据
  - 筛选组合
  - CSV/刷新/导出（如适用）

非目标：
  明确不在本需求范围内的内容。
```

## 11.2 Definition of Done

- 菜单入口可发现，路由可直达。
- 数据真实可用，无空壳卡片/按钮。
- 指标口径写进 spec 并有测试样例。
- 空状态解释原因，不只是空白。
- 筛选条件同时作用于列表、汇总、图表和导出。
- 不泄露密钥、提示词正文和未脱敏数据。
- 不破坏对话、Agent、资源库和工作台三个独立能力。
- Python 测试、Web 测试、TypeScript、ESLint 通过。
- 桌面安装版可启动；CSV 等桌面操作不得导航 WebView。
- 涉及桌面/打包的变更，必须按 `release/README.md` 的「Smoke Test the Build」跑一遍：
  构建产物校验（dmg/sha256/codesign/version.json）、冻结版 `--smoke-test` 退出码 0、
  内置服务可访问、SIGTERM 后无孤儿服务。

## 11.3 非功能要求

```text
性能：
  用量请求明细接口 p95 < 200ms（本地 5 万条账本规模）
  报表聚合 p95 < 1s
  会话列表从 cache 返回 < 500ms

稳定性：
  会话扫描不得阻塞首屏 API
  大日志/ zstd / 损坏日志不得导致 500 或页面崩溃
  刷新周期切换后按新周期执行

安全：
  密钥不进入日志/CSV/浏览器持久化
  OAuth 凭证 0600
  Gateway 访问控制与能力策略不可绕过
```

---

# 12. 后续 spec-kit 优先级建议

1. 用量指标契约与回归测试（Token、缓存、费用、活跃时长、CSV）。
2. 会话来源扩展框架（新增 Agent 只需注册 parser + metadata adapter）。
3. Provider/路由/订阅的端到端契约（OAuth、健康检查、failover）。
4. 上下文优化建议的可解释性与真实重放。
5. 隐私脱敏与 Gateway 访问控制的审计闭环。
6. 桌面原生能力（保存对话框、Quick Panel、快捷键、自动更新）。

---

# 13. 文档索引

- 现有产品规格：`specs/009-product-functional-reference/spec.md`
- Magpie 对齐基线：`specs/007-magpie-python-parity/`
- Agent Runtime 基础：`specs/008-agent-runtime-foundation/`
- 前端入口：`apps/web/app/`
- API 入口：`apps/api/`
- Gateway：`packages/gateway/`
- Agent 平台：`packages/agent_platform/`
- 数据存储：`packages/storage/`
