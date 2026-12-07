# 实现 vs 需求基线审计（009 对照）

**日期**：2026-12-07
**基线文档**：`specs/009-product-functional-reference/spec.md`（2026-12-07 版本）
**被审计对象**：当前 `main` 工作树（含未提交的 `specs/010-usage-metrics-contract/`）
**方法**：静态代码走查 + 路由/前端调用交叉比对 + 现有测试实跑（pytest / vitest）
**结论口径**：只把「有代码/测试证据」的项列为缺陷；无法静态判定的列为「需真机验证」。

## 1. 执行结果

| 检查 | 结果 |
|---|---|
| Python 测试（gateway / agent_platform / model_platform / apps） | 420 passed，**1 failed**（`tests/apps/api/test_local_session_routes.py::test_local_session_routes`） |
| Web 测试（vitest） | 31 files / 194 tests 全部通过 |
| 前端调用 vs 后端路由 | 141 条 Web 调用路径全部有对应后端路由，**0 缺失** |
| 页面路由（009 §10.1） | 22 个页面全部存在（含 `/providers/import`、`/quick`、`/t/[taskId]`） |
| 存储表（009 §7.4） | 除 `plugins` 外全部存在；插件实际表名为 `plugin_records` |

## 2. 缺陷清单

### D1（高）53 周热力图不受任何筛选影响

- 证据：`packages/gateway/request_log.py:449-456` 的 `heat_rows` 查询只有
  `parent_request_id IS NULL AND created_at >= date('now','-370 day')`，完全没有
  start/end/status/agent/model 条件；前端直接使用该结果
  （`apps/web/app/usage/page.tsx:248`）。
- 影响：切换时间范围/状态/Agent/模型后，列表与汇总已更新，热力图仍是全量 53 周数据。
- 对应条款：009 FR-USAGE-002；010 FR-014、US3。

### D2（中）热力图日期键用 UTC 生成，与本地口径错位

- 证据：服务端按本地写入的 `created_at` 前缀分桶（`request_log.py:449`），
  前端用 `date.toISOString().slice(0, 10)` 造键（`apps/web/app/usage/page.tsx:249-252`）。
- 影响：UTC+8 等正时区在本地 08:00 之前，键会整体前移一天，当天数据落到昨天的格子。
- 对应条款：009 §5.1.3 时间口径；010 FR-020。

### D3（高）会话页「含缓存」口径漏掉缓存写入，且下拉切换不完整

- 证据：会话汇总 `tokens` = 输入 + 输出（`apps/api/model_control.py:557,637`），
  响应里没有 `cache_write_tokens`；前端「含缓存」= 汇总 + 缓存读
  （`apps/web/components/usage/SessionsPanel.tsx:171`），趋势/hover 同样只补缓存读。
- 影响：含缓存口径 = 输入+输出+缓存读，与 009 的
  `total = input + output + cached + cache_write` 不一致；「不含缓存」时缓存写入也无处可见。
- 对应条款：009 §5.1.3 / §7.6-2；010 FR-002、FR-005。

### D4（中）请求明细表两个模型列渲染同一字段

- 证据：表头有「请求模型」「发送模型」（`apps/web/app/usage/page.tsx:825-826`），
  但两列单元格都输出 `request.model_requested`（同文件 851、853 行）。
- 影响：「发送模型」列没有独立语义，等于重复列。
- 对应条款：009 §5.1.5 明细表列定义。

### D5（高）未计价模型在请求页显示为 `USD 0.0000`

- 证据：明细费用单元格 `request.cost_usd.toFixed(4)`（`page.tsx:864`），
  请求页汇总费用区只显示金额、无未计价提示（`page.tsx:545-548`）；
  仅会话页有「N 个模型未计价」（`SessionsPanel.tsx:192,198`）。
- 影响：违反「无价格模型显示未计价，不得显示成 0 元已计价」。

- 对应条款：009 §5.1.3 费用口径 / §7.6-7、FR-USAGE-004；010 FR-011。

### D6（高）删除自定义价格后，历史费用不会清空

- 证据：`reprice_usage` 仅在 `cost > 0` 时写库
  （`packages/gateway/request_log.py:500-535`），没有把成本重置为 NULL/0 的分支；
  `DELETE /prices` 调用的正是该函数（`apps/api/model_control.py:847-853`）。
- 影响：删除价格后历史行仍保留旧金额，「未计价」统计永远为 0，改价/删价不可逆。
- 对应条款：009 §5.1.3 费用口径；010 FR-010、FR-012。

### D7（高）会话元数据缓存不区分 home，真实用户数据串入任意实例

- 证据：`_CACHE_PATH = Path.home()/".cache/opentalos/session-metadata.json"`、
  模块导入即 `_load_cache()`（`packages/agent_platform/session_metadata.py:463,477-487`）；
  `list_sessions_fast` 直接 `cached_session_metadata() or scan_session_metadata(self.home)`
  （`packages/agent_platform/sessions.py:105-107`）。
- 影响：使用自定义 `home`（测试、便携模式、数据迁移）时读到的是本机真实缓存，
  现有测试失败即为此：期望 `本地 Codex`，实际返回真实会话标题
  `分析一下该项目有没有bug`。
- 对应条款：009 §3.4.3 缓存索引 / §11.3 稳定性；010 SC-009。

### D8（中）左侧「会话」列表的 Token 恒为 0，等于不展示

- 证据：`list_sessions_fast` 把 `input_tokens/output_tokens/total_tokens` 硬编码为 0
  （`packages/agent_platform/sessions.py:128-131`），页面渲染条件为 `total_tokens > 0`
  （`apps/web/app/conversations/page.tsx:220`）。
- 影响：009 §3.4.3 声称列表展示 Token，实际永远为空。
- 对应条款：009 §3.4.3；010 FR-025（口径三处一致）。

### D9（中）DSH / WorkBuddy 会话的「继续」命令错误

- 证据：继续命令只区分 Codex、Claude Code，其余一律 `pi --resume`
  （`apps/web/components/usage/SessionsPanel.tsx:277-281`）。
- 影响：DSH、WorkBuddy 会话复制出的是 Pi 命令，用户执行会失败。
- 对应条款：009 §3.4.3 继续；FR-CONV-003。

### D10（中）外观设置只在进入 /settings 后才生效

- 证据：`applyAppearance()` 只在设置页的 `useEffect` 中调用
  （`apps/web/app/settings/page.tsx:252-254,878-922`）；全局仅 `layout.tsx` 用
  localStorage 预置 `.dark`，语言由 `AppShell` 读 localStorage（`AppShell.tsx:29-33`）。
- 影响：冷启动直接落在 `/`、`/usage` 等页面时，强调色、字号、字体、壁纸、
  减少动画、对比度不生效，必须进一次设置页。主题与语言正常。
- 对应条款：009 §6.1 / §6.8；FR-SET-003。

### D11（中）空壳 / 失效设置项

- `allowance_display`（额度显示 已用/剩余）有 UI 控件（`settings/page.tsx:551-556`）
  但全仓库无消费点（仅默认值与校验），切换后界面不变。
- `image_model`、`search_model`、`reply_style`、`in_uncached` 等键仅存在于设置页默认值和
  类型定义，既无控件也无消费点（009 §6.4 声称有「图片模型、搜索模型」）。
- 影响：违反 009 §1.1「不保留空壳设置」与 FR-SET-003。

### D12（中）「一天从几点开始」只影响告警，不影响用量日统计

- 证据：`day_start` 唯一消费点 `packages/model_platform/usage_alerts.py:31-32`；
  用量页时间范围固定用 `setHours(0,0,0,0)`
  （`apps/web/components/usage/SessionsPanel.tsx:58-66`、`ContextPanel.tsx:20-27`、
  请求页同理）。
- 冲突：009 §6.1 把「一天开始时间」列为常规设置，§5.1.3 又规定「今天 = 本地 00:00」，
  两者本身矛盾；当前实现各取一半。

### D13（低）009 的 API/表名映射与实现漂移

| 009 写法 | 实际实现 |
|---|---|
| `POST /api/model-control/import` | `POST /api/model-control/import/apply` |
| `/api/m7/access/*` | `/api/m7/sharing/*`、`/api/m7/tools/search-keys/*` |
| `/api/plugins` | `/api/m7/plugins` |
| 表 `plugins` | 表 `plugin_records` |

- 影响：按文档调用会 404；文档作为「需求基线」的可信度下降。

### D14（低）文案宣称「本地拒绝的请求不计入汇总」，实际计入

- 证据：`apps/web/app/usage/page.tsx:537` 文案；但 `usage_report` / `query_requests`
  均未过滤 `billable=0`（`request_log.py:350,732`），失败行仍计入请求数与列表。
- 口径澄清建议：`billable=0` 只应影响费用（现状），还是也排除出请求计数？需定一个。

## 3. 已验证通过项（有证据）

- **刷新周期**：全局定时器只递增 tick，各标签用 `active` 守卫拉取
  （`usage/page.tsx:101-105,120,227`；`SessionsPanel.tsx:110`；`ContextPanel.tsx:66`），
  切换后 `clearTimeout` 无残留；选项覆盖 5s–30m/关闭。
- **CSV**：带当前筛选参数（`model_control.py:788-812`）；桌面走
  `pywebview.api.save_usage_csv`（`model-control-api.ts:546-551` + `apps/desktop/bridge.py:9`），
  不离开页面、无导航。
- **根请求口径**：`parent_request_id IS NULL` 在 list/report/requests/context/heatmap 一致。
- **活跃时长**：SQL 用 `gap <= 300` 秒（`request_log.py:629-640`），符合 5 分钟阈值。
- **重试与计费**：attempt 子行、失败 attempt `billable=0`
  （`tests/gateway/test_request_log.py::test_failed_attempts_are_recorded_but_not_billable`）。
- **改价重算**：保存价格/币种均 `force=True` 重算（`model_control.py:836-862`）。
- **运行记录**：明确标注「不是 Provider 账单」（`apps/web/app/runs/page.tsx:62`）。
- **多语言**：`useLocalizedDom` + `AppShell` 全局监听，切换可逆。

## 4. 口径契约核对（009 §7.6）

| # | 契约 | 状态 |
|---|---|---|
| 1 | `input_tokens` 不含缓存读 | 通过 |
| 2 | `total = input + output + cached + cache_write` | **违反**（会话页「含缓存」缺 cache_write，D3） |
| 3 | 根请求 = `parent_request_id IS NULL` | 通过 |
| 4 | 活跃时长 5 分钟空闲阈值 | 通过 |
| 5 | CSV 与当前筛选一致、不离开应用 | 部分通过（筛选一致；热力图不在 CSV 范围） |
| 6 | 运行 trace Token 不作账单 | 通过 |
| 7 | 无价格模型必须标记未计价 | **违反**（请求页显示 0.0000，D5；删价不清零，D6） |

## 5. 现有自动化测试覆盖缺口

- 无 5 分钟活跃时长的聚合测试（只有 SQL 无断言）。
- 无「筛选同时作用于列表/汇总/图表/CSV/热力图」的回归测试。
- 无「未计价」展示与删价后重算的测试。
- 无会话汇总 cache_write 口径测试。
- 会话列表 API 测试受全局缓存污染（D7）而必然失败。

→ 这些缺口正是 `specs/010-usage-metrics-contract` 要固化的内容。

## 6. 需真机验证（静态无法判定）

- 对话 SSE 流式、停止、Steering、审批、刷新恢复。
- 订阅 OAuth device flow / PKCE 回调、warm-up。
- MCP / 技能 / 插件安装与卸载的实际副作用。
- 桌面托盘、Quick Panel、原生保存对话框、自动更新。
- 5 万条账本下的真实 p95 性能。

## 7. 建议处置顺序

1. D7（缓存串数据，先修测试红）→ D3 / D5 / D6（口径正确性）→ D1 / D2（图表筛选与时间边界）。
2. D4 / D8 / D9 / D10（功能可用性）。
3. D11 / D12（设置与服务语义）→ D13 / D14（文档与文案对齐）。
4. 每一项按宪法要求先补失败测试再修（TDD）。

## 8. 处置决议（2026-12-07）

- 并入 `010-usage-metrics-contract`：D1、D2、D3、D5、D6、D7（口径类，均需先补失败测试再修）。
- 另立 spec（本次不做）：
  - 功能类：D4（明细表重复列）、D8（会话列表 Token）、D9（DSH/WorkBuddy 继续命令）、D10（外观设置冷启动）。
  - 设置类：D11（空壳设置）、D12（一天开始时间语义）。
  - 文档类：D13（API/表名漂移）、D14（拒绝请求计数文案与口径）。
- 日界线决议：D12 的口径定为「统一遵循 day_start」——用量日界线、告警日边界与「今天/7 天/30 天」起点使用同一设置；24h 滚动窗口例外。009 §5.1.3 的「今天 = 本地 00:00」需随实现同步修订。
- 拒绝请求决议（D14）：`billable=0` 的请求保留在请求数/列表/汇总/图表/CSV 中，仅不计费；页面文案改为如实说明，不再写“不计入汇总”。

### 规划期补记（`/speckit.plan` 阶段发现）

**D15（高）CSV 导出缺少根请求过滤。** `request_log.py:930-985` 的 `export_csv` 从空 `clauses` 起步，没有
`parent_request_id IS NULL`，重试 attempt 子行会出现在 CSV，而列表/汇总只有根请求。违反 FR-015、SC-005。

**D16（高）概览卡片口径错误。** `usage_summary()` 的 `requests` 为 `COUNT(*) WHERE status='ok'`：既把 attempt
子行算作请求，又排除失败根请求；`total_tokens` 只算 `input+output+cached`，漏 `cache_write_tokens`。概览卡片
直接消费该响应（`usage/page.tsx:475-490`）。违反 FR-002、FR-007、009 §5.1.4。

两项均并入本 spec（口径类）。
