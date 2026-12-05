# Feature Specification: Agent Runtime Foundation

**Feature Branch**: `008-agent-runtime-foundation`

**Created**: 2026-12-05

**Status**: Draft

**Input**: User description: "Agent runtime foundation: session event ledger, live state and token monitoring, capability policy auditing, and gateway request correlation"

## User Scenarios & Testing *(mandatory)*

### User Story 1 - 实时查看每个 Session 的运行状态 (Priority: P1)

作为使用 OpenTalos 的用户，我希望打开一个正在执行的任务时，能看到它当前处于什么状态、正在执行哪个步骤、是否在等待工具或审批，以及是否失败或被取消，这样我不需要盯着日志猜测 Agent 在做什么。

**Why this priority**: 这是“每个对话的 session 可以监测运行状态”的最小可用能力；没有它，后续的 Token、能力和外部 Agent 监控都没有承载对象。

**Independent Test**: 新建一个任务并执行，打开 Session 监控区域；状态应依次从空闲进入运行、工具调用、完成；刷新页面后仍能恢复当前状态；取消后立即显示已取消。

**Acceptance Scenarios**:

1. **Given** 一个空闲 Session，**When** 用户发送一条消息，**Then** Session 在一个可感知的短时间内显示为运行中，并显示当前轮次。
2. **Given** Session 正在调用工具，**When** 工具开始和结束，**Then** 监控区域分别显示工具运行中和工具完成，且保留工具名称和耗时。
3. **Given** Session 正在运行，**When** 用户刷新页面或断线重连，**Then** 页面恢复当前状态和历史事件，不出现重复事件或状态倒退。
4. **Given** Session 正在等待审批，**When** 用户批准或拒绝，**Then** 状态进入继续执行或已取消，并记录审批事件。
5. **Given** Session 执行失败，**When** 用户查看监控区域，**Then** 能看到失败阶段和可读错误，而不是永久停留在运行中。

---

### User Story 2 - 按 Session 统计 Token 与成本 (Priority: P1)

作为用户，我希望每个 Session 都能看到输入、输出、缓存、推理 Token 和估算成本，并且这些数字能与 Gateway 请求明细对上，这样我能知道一次对话真正花了多少。

**Why this priority**: Token 消耗量是用户明确要求的核心指标；如果只有全局用量而无法归因到 Session，就无法优化 Agent 行为。

**Independent Test**: 执行一次包含主模型调用和至少一次工具调用的 Session；Session 汇总的 Token 与 Gateway 请求明细之和一致，刷新后仍保留，历史 Session 可查询。

**Acceptance Scenarios**:

1. **Given** 一个 Session 发生多次模型请求，**When** 请求完成，**Then** Session 汇总的输入、输出、缓存、推理和总 Token 实时增加。
2. **Given** Gateway 对一次请求进行重试，**When** 重试成功，**Then** 只把实际计费的成功请求计入 Session，避免重复计数。
3. **Given** 一个 Session 使用多个 Provider 或模型，**When** 查看汇总，**Then** 可以按 Provider 和模型拆分 Token 与成本。
4. **Given** 用户删除或归档 Session，**When** 查看历史用量，**Then** 历史账本仍保留，不因界面删除而丢失。
5. **Given** 没有 Token 数据的旧 Session，**When** 查看详情，**Then** 显示为“未知”而不是 0。

---

### User Story 3 - 用开关控制 Agent 能力并确保不可绕过 (Priority: P1)

作为用户，我希望通过开关控制一个 Session 可用的技能、工具、MCP、Shell、文件访问、网络访问、子 Agent 和记忆能力，并确保关闭的能力不会被模型通过工具调用绕过。

**Why this priority**: “Agent 所有能力都可以通过开关控制”是产品定位的一部分；只在界面上隐藏开关但运行时仍可执行，会形成安全缺陷。

**Independent Test**: 在一个 Session 中关闭 Shell 和文件写入；让模型请求这些工具；运行时必须拒绝执行，并记录被拒绝的能力和原因；打开后同一 Session 可正常执行。

**Acceptance Scenarios**:

1. **Given** Session 关闭了某个工具能力，**When** 模型请求该工具，**Then** 请求被拒绝，Session 继续运行或按策略结束，且不产生工具副作用。
2. **Given** 一个高风险能力设置为“每次询问”，**When** 模型首次请求，**Then** 用户收到审批提示；拒绝后该次调用不执行。
3. **Given** 用户在 Session 运行中修改能力开关，**When** 下一次工具请求到达，**Then** 使用最新策略，且变更写入审计事件。
4. **Given** 一个能力被禁用，**When** 模型通过别名、子 Agent 或嵌套工具间接请求，**Then** 仍然被同一策略拦截。
5. **Given** 用户查看 Session 详情，**When** 打开能力面板，**Then** 能看到当前实际生效的能力和来源，而不只是界面默认值。

---

### User Story 4 - 把 Gateway 请求和 Agent 步骤关联起来 (Priority: P2)

作为维护者，我希望每个 Gateway 请求都能关联到 Session、轮次和 Agent 运行，这样出现延迟、失败或成本异常时，可以从 Session 一路追到具体 Provider 请求。

**Why this priority**: 这是监控、账单和故障排查的连接层；没有关联，Session 监控只能看到表面状态。

**Independent Test**: 执行一个 Session，检查其事件流和 Gateway 请求记录；每条模型请求都应带有相同的 Session 标识和对应的轮次/运行标识，且能从运行记录跳转到请求详情。

**Acceptance Scenarios**:

1. **Given** 一个 Session 发起模型请求，**When** 请求写入账本，**Then** 记录 Session、轮次、Agent 运行和父请求标识。
2. **Given** 一次请求失败并重试，**When** 查看 Session 时间线，**Then** 能区分失败尝试和最终成功请求。
3. **Given** 用户查看某个 Session 的成本，**When** 下钻到 Provider 明细，**Then** 只显示该 Session 关联的请求。
4. **Given** 外部客户端直接调用 Gateway，**When** 没有 Session 标识，**Then** 请求仍正常记录为独立请求，不伪造 Session 关联。

---

### User Story 5 - 外部 Agent 运行进入同一监控模型 (Priority: P2)

作为用户，我希望 Codex、Pi、Claude Code、dsh 等外部 Agent 启动后，也能以 Session/运行记录的形式出现在 OpenTalos 中，显示启动、输出、工具活动、结束和失败状态。

**Why this priority**: 这是统一管理本地外部 Agent 的基础；先建立事件模型，再逐步接入各 Agent 适配器，避免一次性重写进程管理。

**Independent Test**: 启动一个已接入的外部 Agent，确认 OpenTalos 中出现对应运行记录，状态从启动变为运行，输出事件可见，停止后进入已结束；Agent 崩溃时进入失败并保留最后输出。

**Acceptance Scenarios**:

1. **Given** 外部 Agent 已安装并配置，**When** 用户从 OpenTalos 启动它，**Then** 创建一条运行记录并实时显示启动状态。
2. **Given** 外部 Agent 输出日志，**When** 运行中，**Then** 输出以事件形式进入时间线，并可区分标准输出和错误输出。
3. **Given** 外部 Agent 被停止或崩溃，**When** 进程退出，**Then** 运行记录进入已结束或失败，不遗留运行中状态。
4. **Given** 外部 Agent 不可执行或版本不兼容，**When** 用户尝试启动，**Then** 返回可读错误，不创建永久运行记录。

---

### Edge Cases

- OpenTalos 或 Gateway 在 Session 运行中崩溃，重启后如何避免永久 `running`？
- SSE 断线、页面刷新、网络抖动后，如何保证事件不丢失、不重复、不乱序？
- Provider 超时后重试，Token 和成本如何避免重复计入？
- 用户在工具执行中取消 Session，工具进程如何终止，状态如何收敛？
- 能力开关在 Session 中途变化，正在执行的工具是否继续，后续调用是否使用新策略？
- 外部 Agent 可执行文件被卸载或路径变化，运行记录如何收敛？
- 多个进程同时写入 SQLite 时，如何避免锁等待拖垮请求？
- 时间跨天、时区变化或系统时钟回拨时，Session 历史和日统计如何保持可解释？
- 旧 Session 没有事件或 Token 数据时，界面如何区分“0”和“未知”？

## Requirements *(mandatory)*

### Functional Requirements

- **FR-001**: System MUST create a durable Session record for every user task/conversation that executes an Agent.
- **FR-002**: System MUST represent Session lifecycle states including idle, running, waiting for approval, tool running, completed, failed, and cancelled.
- **FR-003**: System MUST append state changes and significant Agent actions to an ordered, immutable Session event history.
- **FR-004**: System MUST provide a live event stream for an active Session and a replay/snapshot mechanism after reconnection.
- **FR-005**: System MUST preserve event ordering and prevent duplicate delivery during reconnect.
- **FR-006**: System MUST aggregate Token usage by Session, turn, Agent run, Provider, and model.
- **FR-007**: System MUST record input, output, cached, reasoning, and total Token counts when known, and explicitly represent unknown values when unavailable.
- **FR-008**: System MUST record estimated cost per Session and per request using the configured model pricing and currency.
- **FR-009**: System MUST correlate Gateway requests with Session, turn, Agent run, and parent request identifiers when those identifiers exist.
- **FR-010**: System MUST allow Gateway requests without Session identifiers to be recorded as standalone requests.
- **FR-011**: System MUST expose a capability manifest describing tools, skills, MCP servers, subagents, shell, file access, network, memory, and other supported capabilities.
- **FR-012**: System MUST support per-Session capability policy including enabled/disabled state, approval policy, and sandbox policy.
- **FR-013**: System MUST enforce capability policy before executing any tool or external action, including indirect calls through subagents or aliases.
- **FR-014**: System MUST record capability decisions and denials in the Session audit history.
- **FR-015**: System MUST allow users to cancel an active Session and terminate or detach associated work safely.
- **FR-016**: System MUST recover or fail stale running Sessions after process restart, without leaving permanent running states.
- **FR-017**: System MUST retain Session history and usage records across application restarts and support filtering by time range and Agent/Provider.
- **FR-018**: System MUST represent external Agent runs with start, output, stop, failure, and exit information in the same Session/run model.
- **FR-019**: System MUST expose documented APIs or contracts for Session state, event replay, usage, capability policy, and cancellation.
- **FR-020**: System MUST return clear validation errors for invalid Session identifiers, capability names, policies, and usage filters.

### Key Entities

- **Session**: 一次用户任务或对话的执行容器；包含状态、创建时间、更新时间、Agent、当前轮次和汇总用量。
- **Turn**: Session 内的一次用户输入及其对应的 Agent 响应；关联多个 Agent 运行和 Gateway 请求。
- **SessionEvent**: 不可变事件；包含 Session、事件类型、发生时间、状态、关联轮次/运行/请求和可展示 payload。
- **UsageRecord**: 一次模型请求或工具调用的 Token/成本记录；包含输入、输出、缓存、推理、总 Token、成本、币种和 Provider。
- **CapabilityDefinition**: 一个可被开关控制的能力；包含标识、类型、默认值、风险级别、审批策略和描述。
- **CapabilityPolicy**: 某个 Session 实际生效的能力策略；包含启用列表、审批规则、沙箱规则和策略来源。
- **AgentRun**: 一次 Agent 执行；包含 Session、轮次、Agent 类型、父子关系、状态和时间范围。
- **GatewayRequest**: 一次 Provider 请求；包含请求标识、Provider、账号、模型、Token、成本、状态和关联 Session 信息。
- **ExternalAgentRun**: 外部 Agent 的运行记录；包含可执行文件、版本、进程状态、输出事件和退出信息。

## Success Criteria *(mandatory)*

### Measurable Outcomes

- **SC-001**: 在任务开始执行后 1 秒内，Session 监控界面能够显示运行状态。
- **SC-002**: 状态变化在 500 毫秒内反映到已连接的客户端。
- **SC-003**: 页面刷新或网络重连后 2 秒内恢复最新状态和历史事件，且不产生重复事件。
- **SC-004**: Session 汇总的 Token 和成本与关联 Gateway 请求明细之和的误差不超过 0.1%。
- **SC-005**: 10 个并发 Session 连续运行 30 分钟，不出现 SQLite 写锁导致的请求失败。
- **SC-006**: 被禁用能力在自动化测试中执行次数为 0，包括通过子 Agent 和别名间接调用的情况。
- **SC-007**: 100% 的能力开关变更和拒绝事件都能在 Session 审计历史中查到。
- **SC-008**: 30 天内的 Session 历史和用量记录可查询，且重启后不丢失。
- **SC-009**: 进程崩溃后重启，所有遗留的运行中 Session 都能被恢复或标记为失败，不出现永久运行中状态。
- **SC-010**: 至少一个外部 Agent 适配器可以启动、输出日志、停止并正确进入结束或失败状态。

## Assumptions

- 当前阶段面向单用户桌面场景，不引入多用户、团队协作或远程多租户。
- 继续使用 Python/FastAPI + Next.js/React + SQLite，不整体更换技术栈。
- Session 历史默认保留 30 天，后续可配置；旧数据通过迁移保留。
- SQLite 使用 WAL 和单写者/重试策略解决多进程写入，不在本阶段迁移 PostgreSQL。
- 外部 Agent 作为独立 Supervisor 能力逐步接入，本规格先定义运行记录和事件模型。
- 高风险能力的审批和沙箱能力依赖现有工具执行层逐步增强。
- 所有新增外部接口必须提供请求/响应模型和错误语义。
