# Phase 0 Research — 用量指标契约与回归防护

**输入**：`spec.md`（27 条 FR、10 条 SC）、`audit-implementation-vs-reference.md`（D1–D14 + 规划期新增
D15/D16）
**结论**：无 NEEDS CLARIFICATION；所有技术未知项已在仓库内找到既有模式可复用。

## 规划期新增缺陷（补记审计）

**D15 — CSV 导出缺少根请求过滤。**
`packages/gateway/request_log.py:930-985` 的 `export_csv` 从空 `clauses` 起步，只有 provider/account/
时间/状态/搜索/agent/model 条件，没有 `parent_request_id IS NULL`；而 `query_requests`
（同文件 732 行）与 `usage_report`（350 行）都有。结果：重试 attempt 子行出现在导出里，页面列表里没有。
违反 FR-015（导出与页面行集合一致）、SC-005。

**D16 — 概览卡片的总请求与 Gateway Token 不合约口径。**
`usage_summary()`（`request_log.py:852-1000`）：
- `COUNT(*) ... WHERE status = 'ok'` 没有 `parent_request_id IS NULL` → 把 attempt 子行算进"总请求"；
- 同时排除失败根请求 → "总请求"既不等于根请求数，也不等于成功请求数；
- `total_tokens` 只算 `input + output + cached`（1007 行附近），漏 `cache_write_tokens`。
概览卡片直接消费该响应（`apps/web/app/usage/page.tsx:475-490`）。违反 FR-002、FR-007、§5.1.4。

## R1 — 唯一过滤构建器：`FilterSpec`

**Decision**: 在 `packages/gateway/request_log.py` 引入私有数据类 `FilterSpec`（`start, end, status,
search, agent, model`）与 `FilterSpec.where()`，返回 `(sql, values)`；`usage_report`、`query_requests`、
`usage_summary`、`export_csv`、热力图全部用它生成 WHERE。热力图额外接受 53 周固定窗口（`start` 为空时用
`date('now','-370 day')`），但仍拼接 fail/status/agent/model 条件。

**Rationale**: 现状是 4 处手写 WHERE，已经漂移出 D15/D16/D1 三处不一致。一个 6 字段的 dataclass 比"通用
查询框架"小得多，符合宪法 IV（可读性优先、拒绝过度工程）。

**Alternatives considered**:
- 抽出 `UsageQuery` 服务类 + 各指标方法：过度抽象，收益不明显，被拒。
- 用 SQL 视图统一：需要建视图与迁移，SQLite 视图对动态筛选无收益，被拒。

## R2 — 请求数口径统一为"根请求"

**Decision**: 所有统计请求数的地方（列表、汇总、趋势、热力图、CSV、概览）统一 `parent_request_id IS NULL`；
`usage_summary` 同时去掉 `status = 'ok'` 对 `requests` 的限制（Token/费用仍只累加所有根请求真实值，失败请求
Token 为 0）。供应商/客户端/模型拆分继续只在 `status = 'ok'` 上聚合，避免失败行污染分布。

**Rationale**: 009 §5.1.4 "总请求 = 根请求数"；失败根请求也是用户发起的真实请求，排除会让"总请求"和
"失败数"对不上账。

**Alternatives considered**: 只计成功根请求（现状近似）→ 与"总请求"语义冲突；计所有行 → 重试重复计数。

## R3 — 单一 token 合计：`token_total()`

**Decision**: `packages/gateway/request_log.py` 新增模块级 `token_total(input, output, cached,
cache_write) -> int`；所有 SQL 里的合计表达式与 Python 侧合计都引用同一公式常量；前端在
前端不再重复计算合计，直接消费服务端返回的 `total_tokens`。会话聚合响应补齐
`cache_write_tokens`，`summary.tokens` 明确为"不含缓存"，另给 `total_tokens`（含缓存，四元组合计）。

**Rationale**: 009 §7.6-2 是唯一公式；现在后端 SQL 有 8 处、前端有 3 处各自拼公式，已出现遗漏（D3/D16）。

**Alternatives considered**: 只在前端修公式 → 后端摘要仍错，CSV 仍错。

## R4 — 会话聚合补齐缓存写与会话级合计

**Decision**: `usage_sessions`（`apps/api/model_control.py`）的 summary 增加
`cache_write_tokens`、`tokens`（= 输入+输出，不含缓存）、`total_tokens`（四元组合计）、
`unpriced_models`、`unpriced_requests`；`daily` 每项同样给出 `tokens` 与 `total_tokens`；
前端「含 / 不含缓存」切换分别消费 `tokens` / `total_tokens`，趋势与 hover 同步。

**Rationale**: 现在的"含缓存"由前端二次相加缓存读，既漏缓存写又让同一数字有两个来源。

**Alternatives considered**: 前端继续加 `cached_tokens` → 无法看到缓存写，且口径分散。

## R5 — "未计价"成为可表示、可逆的状态

**Decision**:
- `model_platform.pricing.estimate_cost` 在"无自定义价且无内置估算价"时返回 `None`（与
  `core/pricing.py` 既有约定一致），有价时返回 `float`；新增 `resolve_price()` 供需要判断"是否有价"的
  调用方使用。
- 写入路径 `gateway/service.py:_cost_for` 与 `agent_loop` 保持 Optional 语义，无价时 `cost_usd = NULL`。
- `reprice_usage(force=True)` 全表重算：有价写金额（允许 0），无价写 `NULL`；不再有"只在 cost>0 时写"的
  分支。
- API 行级新增 `unpriced: bool`（= `cost_usd IS NULL`），汇总新增 `unpriced_requests` /
  `unpriced_models`；前端未计价显示"未计价"，不显示 `USD 0.0000`。

**Rationale**: 现有 0 同时表示"有价但 0 token"和"没价"，删除价格后无法回到未计价（D6）。
SQLite 的 REAL 列允许 NULL，无需迁移。

**Alternatives considered**: 新增 `is_priced` 列 → 需要迁移且与 `cost_usd IS NULL` 语义重复。

## R6 — 日界线由 `day_start` 决定

**Decision**: 新增前端纯函数 `usageRange(period, dayStart, now)`（`apps/web/lib/usage-range.ts`），
统一为三个用量面板产出 `start`/`end` 本地时间字符串；`today/7d/30d/90d` 的起点是"最近一次 day_start"，
`24h` 是 `now - 24h`。`day_start` 从 `AppSettingsStore` 读取（已有 0–23 校验），告警侧继续使用同一字段
（`usage_alerts.py` 已有实现），后端不做时区换算（账本按本地时间写入）。

**Rationale**: 决策 A 要求统计与告警同源；把边界计算放在前端纯函数里可单测、可复用到三个面板，避免每个面板
各写一遍 `setHours(0,0,0,0)`。

**Alternatives considered**: 后端换算 day_start → 需要在每条查询里注入时区逻辑，且 WebView 与 API 时区可能
不同；被拒。

## R7 — 热力图：过滤 + 本地日期键

**Decision**: 服务端 `usage_report` 的 `heatmap` 使用 `FilterSpec`，窗口固定为 53 周并按本地日期分桶；
前端用 `localDateKey(date)`（`getFullYear/getMonth/getDate` 拼接）替代 `toISOString().slice(0,10)`，
栅格生成改为"按天回退 370 天"的本地日期循环。tooltip 与格子共用同一 key。

**Rationale**: D1/D2；`created_at` 是本地无时区字符串，任何 UTC 转换都会在日界处错位。

**Alternatives considered**: 把 `created_at` 改成 UTC 存储 → 需要迁移全量账本，超出本次范围。

## R8 — 元数据缓存按数据目录隔离

**Decision**: `scan_session_metadata(home=None, cache_path=None)` 与 `cached_session_metadata(cache_path)`
接受显式路径；缓存文件内容改为 `{"home": str(home), "scanned_at": ..., "sessions": [...]}`；读取时校验
`home` 与当前实例一致且 `scanned_at` 在 24h 内，否则视为未命中。`apps/api/main.py` 传入
`user_data_dir() / "cache" / "session-metadata.json"`，`LocalSessionService.list_sessions_fast` 传入同一
路径（由构造参数注入，默认保持向后兼容）。

**Rationale**: D7 的根因是模块级 `_CACHE_PATH` 与 `_LAST_RESULT` 全局单例；参数化后测试天然隔离，
便携/自定义数据目录也不会串数据。

**Alternatives considered**: 在缓存 key 里拼 home 哈希 → 仍然共享 `_LAST_RESULT` 全局状态，进程内切换仍会串。

## R9 — 拒绝请求口径（决策 A）

**Decision**: 保持 `billable=0` 行进入列表/汇总/图表/CSV，仅不产生费用；请求页文案改为
"被拒绝的请求计入请求数，但不计费"；CSV 保留 `billable` 列。

**Rationale**: 与 009 §5.1.3 "标记 billable=0、不计入有效成本"一致；保留审计可见性。
**Alternatives considered**: 默认隐藏（B）→ 用户看不到被拦截的证据；加子计数（C）→ 增加 UI 面积，收益低。

## R10 — 回归测试策略

**Decision**: 三层固定：
1. **账本层**（`tests/gateway/`）：直接构造 `GatewayRequestLog`，断言 §10.3 固定样例
   （100/50/1000/20 → 1170，命中率 1000/1100），筛选组合、根请求、CSV 行集合、reprice 清零、5 分钟活跃。
2. **API 层**（`tests/apps/api/`）：断言 `usage/report|requests|sessions|context|csv|usage` 的字段与
   数值一致（同一份 fixture 数据，六处对比）；未计价字段与空状态。
3. **前端**（`apps/web/lib/*.test.ts`）：`usageRange` / `localDateKey` / 分位数过滤纯函数；
   面板层只测"切换后渲染正确值"的最小用例。

**Rationale**: 宪法 I（TDD）与 V（文档）；把口径断言放在最底层，避免同一逻辑在多层重复断言导致测试脆弱。

**Alternatives considered**: 只做端到端 UI 测试 → 慢且无法覆盖 SQL 聚合；只做后端 → 覆盖不到前端二次求和
（正是 D3 的成因）。
