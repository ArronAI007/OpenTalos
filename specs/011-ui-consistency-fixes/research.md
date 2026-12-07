# Phase 0 Research — 会话与用量界面一致性修复

**输入**：`spec.md`（16 FR / 6 SC）、审计 D4/D8/D9/D10
**结论**：无 NEEDS CLARIFICATION；关键不确定项（DSH/WorkBuddy 的 CLI）已用本机证据排除。

## R1 — 会话 Token 在 API 边界合并

**Decision**: `GET /api/local-sessions` 在路由层把账本聚合结果合并进每个会话条目：
`tokens: number | null`、`tokens_missing: boolean`。聚合由
`GatewayRequestLog.session_tokens_by_session()` 提供（`SELECT client_name, session_id, SUM(input+output) …
WHERE source='session' AND parent_request_id IS NULL GROUP BY 1,2`），不新增解析器。

**Rationale**: 账本已是 010 固化的唯一用量来源；会话文件解析只负责"有哪些会话"。在 API 层合并避免
`agent_platform` 依赖 `gateway`，也避免前端调用两个接口再拼。

**Alternatives considered**:
- 在 `SessionMetadataScanner` 解析 usage → 会与账本口径分叉，被拒。
- 前端另调 `/usage/sessions` 再 join → 两次请求 + 两份分页语义，被拒。
- 新增 `local_sessions.tokens` 表 → 需要迁移，且账本已可聚合，被拒。

## R2 — 来源 → 账本 `client_name` 的映射

**Decision**: 使用 `packages/agent_platform/sessions.py::_SOURCE_NAMES` 作为唯一映射：
`codex→Codex`、`claude-code→Claude Code`、`pi→Pi`、`dsh→DeepSeek Harness`、`workbuddy→WorkBuddy`。
导入器写账本时用的正是同一组标签（`session_usage.py` 的 `label`）。

**Rationale**: 两侧同源，避免再维护第三份映射；测试用固定标签断言。

**Alternatives considered**: 用 `source` 字段直接关联（账本 `source` 恒为 `session`，无法区分 Agent），被拒。

## R3 — 继续命令：一个纯函数、未知来源不猜

**Decision**: 新建 `apps/web/lib/session-resume.ts`：

```ts
resumeFor(source, sessionId, cwd): { command: string | null; reason?: string }
```

- `codex` → `cd '<cwd>' && codex resume <id>`
- `claude-code` → `cd '<cwd>' && claude --resume <id>`
- `pi` → `cd '<cwd>' && pi --session <id>`
- `dsh` / `workbuddy` / 其他 → `{ command: null, reason: "该来源暂不支持一键继续" }`
- `cwd` 为空 → 省略 `cd` 段并返回 `reason: "会话未记录工作目录"`

**Rationale**: 本机 `pi --help` 确认按 id 继续用 `--session`（`--resume` 是交互式选择器）；`dsh`/`workbuddy`
在本机没有可执行文件，无法验证语法——因此不生成命令，符合 spec 的安全默认值。

**Alternatives considered**:
- 保留 `pi --resume` 兜底 → 对 DSH/WorkBuddy 必然失败，且对 Pi 语义也不对，被拒。
- 让后端返回命令字符串 → 命令属于展示层关注点，且后端不掌握用户 shell 环境，被拒。

## R4 — 请求明细列取舍

**Decision**: 删除「发送模型」列，保留「请求模型」（`model_requested`）与「实际模型」（`model_resolved`）；
表头 17 列 → 16 列。若未来需要"上游实际发送值"，再引入独立字段与列。

**Rationale**: 账本只有两个模型字段；重复列会让用户误判路由改写。

**Alternatives considered**: 把 `routing_trace.attempts[]` 的模型摊平成"发送模型"——数据不稳定且为空时误导，被拒。

## R5 — 外观启动应用

**Decision**: 把 `applyAppearance()` 抽到 `apps/web/lib/appearance.ts`（纯 DOM 操作 + 缓存写入），
`AppShell` 在挂载时执行两步：

1. 读 localStorage `opentalos.appearance.v1`，校验后立即应用（首屏不闪）；
2. `getAppSettings()` 返回后再应用一次并回写缓存（失败则保留第 1 步结果）。

设置页改用同一函数；主题/语言仍保留 `layout.tsx` 的 inline 预置脚本防 FOUC。

**Rationale**: 现有实现只有设置页调用 `applyAppearance`，且主题/语言走另一套 localStorage 键；两套机制是
漂移的根因。

**Alternatives considered**:
- 在 `layout.tsx` 内联全部外观（需要把 6 项设置序列化进 HTML）→ 体积大且易与运行时不一致，被拒。
- 引入主题 Provider 全局状态 → 为 6 个 DOM 属性引入状态库属过度工程，被拒。

## R6 — 缓存格式与失败降级

**Decision**: 缓存为扁平 JSON `{v: 1, theme, language, accent, text_size, ui_font, code_font, wallpaper,
reduce_motion, contrast}`。读取时逐字段类型校验，非法则整体回退默认并删除坏缓存；写入用 try/catch 静默失败。

**Rationale**: 隐私模式下 localStorage 可能抛异常；坏缓存不能阻止应用启动（FR-015）。

**Alternatives considered**: 直接存服务端设置 JSON → 含无关/敏感字段（价格、token），不适合放浏览器，被拒。

## R7 — 测试策略

**Decision**:
1. **API 层**（pytest）：`tests/apps/api/test_local_sessions_usage.py` — 账本有记录 → Token 正确；
   无记录 → `tokens=null` + `tokens_missing=true`；同 id 不同来源不串值；重复导入不重复累加。
2. **账本层**（pytest）：`session_tokens_by_session()` 聚合口径（不含缓存）。
3. **纯函数**（vitest）：`resumeFor` 五个来源 + 空 cwd + 引号转义；`appearance.ts` 的缓存校验/序列化。
4. **组件**（RTL）：`SessionsPanel` 对 dsh 会话显示"不支持"且无复制按钮；`conversations` 页显示"未知"。

**Rationale**: 把可断言逻辑压到纯函数与 API 层，组件测试只保留行为断言，避免脆弱。

**Alternatives considered**: 只做端到端 UI 测试 → 慢且无法覆盖账本合并；被拒。
