# Quickstart — 验证「用量指标契约与回归防护」

**目标**：用可复现的命令证明 27 条 FR / 10 条 SC 成立。所有步骤在本机完成，不依赖真实 Provider。

## 1. 前置

```bash
cd /Users/arron/Desktop/ArronAI007/OpenTalos
uv sync --all-groups            # 已初始化可跳过；后端统一用 .venv
cd apps/web && pnpm install     # 已初始化可跳过
```

数据目录：`OPENTALOS_DATA_DIR`（默认仓库 `.data`）；会话日志只读自 `~/.codex`、`~/.claude`、`~/.pi`、
`~/.dsh`、`~/.workbuddy`。

## 2. 自动化验证（第一道门）

```bash
# 后端：账本、API、会话元数据、价格
.venv/bin/pytest -q tests/gateway tests/apps/api tests/agent_platform tests/model_platform

# 前端：时间范围/日期键/token 合计/面板最小渲染
cd apps/web && pnpm test

# 规范
cd apps/web && pnpm lint
```

**通过标准**：0 failed；`tests/apps/api/test_local_session_routes.py` 不再是红色（D7 回归）。

## 3. 指标固定样例（SC-001 / SC-002）

构造一条请求：`input=100, output=50, cached=1000, cache_write=20`。

| 检查点 | 期望 |
|---|---|
| `/usage` → `total_tokens` | `1170` |
| `/usage/requests` → 该行 `total_tokens` | `1170`，`input_tokens=100`（不含缓存） |
| `/usage/sessions` → `summary.tokens` / `summary.total_tokens` | `150` / `1170` |
| `/usage.csv` → 该行 `total_tokens` | `1170` |
| 命中率（四处） | `90.9%`（`1000 / 1100`） |

对应自动化：`tests/gateway/test_request_log.py::test_token_contract_fixed_sample`、
`tests/apps/api/test_model_control_routes.py::test_usage_surfaces_agree`。

## 4. 逐场景手工验证

> 启动：`./scripts/start.sh`（Web 3010 / API 8400 / Gateway 3421），或桌面壳启动。

### 4.1 费用可解释、未计价显式（FR-010–013，SC-003）

1. 设置 → 模型 → 价格：给模型 `A` 配置输入/输出价，模型 `B` 保持无价。
2. 各发起一次调用；打开用量 → 请求。
   - 期望：`A` 行有金额；`B` 行显示“未计价”，**不显示** `USD 0.0000`；汇总出现“N 个模型未计价”。
3. 删除 `A` 的价格，重新加载请求页。
   - 期望：`A` 的历史行回到“未计价”，金额消失（不是保留旧值）。
4. 把币种从 USD 改为 CNY。
   - 期望：历史金额按新币种重算，Token 数字不变。

### 4.2 筛选一致性（FR-014–017，FR-027，SC-002/SC-005）

1. 请求页选择：今天 + 失败 + 某 Agent + 某模型。
   - 期望：列表、顶部汇总、趋势图、53 周热力图、来源卡、Provider/客户端聚合、CSV **全部**只含同时满足
     四个条件的行。
2. 切换到一个无结果的组合。
   - 期望：显示说明性空状态；汇总/图表不显示伪造的 0 值图形。
3. 点击“导出 CSV”。
   - 期望：浏览器下载 / 桌面原生保存对话框；页面不跳转、筛选保持；CSV 行数 = 列表 `total`
     （含被拒绝请求，重试 attempt 不出现）。
4. 请求页文案。
   - 期望：说明“被拒绝的请求计入请求数，但不计费”，不再出现“不计入汇总”。

### 4.3 会话页口径（FR-004/005/018/019，SC-006）

1. 打开用量 → 会话，切换“含缓存 / 不含缓存”。
   - 期望：含缓存 = 输入+输出+缓存读+缓存写；不含缓存 = 输入+输出；缓存读/写始终单列。
2. 悬停每日趋势柱。
   - 期望：Token 与当前切换口径一致（含缓存时包含缓存写）。
3. 构造同一会话请求间隔 3 分钟与 20 分钟。
   - 期望：活跃时长只累计 3 分钟；20 分钟间隔不计入。
4. 点击项目/模型排行整行。
   - 期望：下钻后汇总 Token 与原排行一致；hover 提示“点击只看这一项”与实际点击区域一致。

### 4.4 日界线与刷新（FR-020–022，SC-007/SC-010）

1. 设置 → 额度 → “一天从几点开始”设为 `06:00`。
2. 用量 → 请求 → 今天。
   - 期望：起点是最近一次本地 06:00；在 03:00 查看时起点是前一天 06:00。
3. 切到 7 天 / 30 天。
   - 期望：起点为对应天数前的本地 06:00；24h 仍为“当前时刻往前 24 小时”。
4. 刷新周期设为 1 分钟，停留在“会话”标签。
   - 期望：只有会话标签请求；其他标签无网络请求；页面显示“更新于 …”。
5. 设为“关闭”。
   - 期望：无自动请求；手动“刷新”仍可用。

### 4.5 上下文与隐私（FR-023，SC-008）

1. 打开用量 → 上下文，任意时间范围。
   - 期望：只有占用/压缩/缓存统计；提示词正文为空，并解释“OpenTalos 不保存提示词正文”。
2. 搜索数据目录与 `chat.db`。
   - 期望：不存在以消息正文为内容的行（`gateway_requests` 只存元数据）。

### 4.6 会话缓存隔离（FR-026，SC-009）

```bash
# 用临时数据目录指向一份"别的 home"的缓存，接口不得展示其内容
OPENTALOS_DATA_DIR=/tmp/ot-a .venv/bin/python -c "…"   # 见 tests/apps/api 中的等价用例
```

期望：`/api/local-sessions` 只返回当前数据目录对应 home 的会话；损坏的缓存文件不导致 500。

### 4.7 边界与稳定性（SC-009）

1. 预置一份 zstd 压缩会话、一份截断 JSON、一份无 usage 字段的会话。
   - 期望：列表仍可打开；坏会话单独标记；用量页不整体失败。
2. 账本插入 5 万行后切换筛选。用 `scripts/bench_usage.py` 复现（本机、合成数据、
   5.5 万行密集分布在一小时内，取 5 轮 p50/p95）：

   ```bash
   .venv/bin/python scripts/bench_usage.py --rows 55000 --runs 5
   ```

   - 一次性聚合建表（首次查询/改价后）：约 0.9–1.7s（55k 行），之后由增量刷新维持
   - 请求明细（筛选 + limit 100）：p50 ≈ 80ms / p95 ≈ 145ms（目标 < 200ms ✅）
   - CSV 导出（筛选后全量，55k 行 / 11.5MB）：首字节 ≈ 15–120ms，总时长 ≈ 2.5–3.0s
     （流式分批输出，首字节不再等全部生成；总时长受 11.5MB 文本生成限制）
   - 报表聚合（全部 / 30 天）：**p50 ≈ 12ms / p95 ≈ 18ms**（目标 < 1s ✅，014 rollup）
   - 会话聚合（全部）：**p50 ≈ 290ms / p95 ≈ 650ms**（目标 < 1s ✅，014 rollup）
   - 账本概览（`usage_summary`，014 rollup）：p50 ≈ 37ms / p95 ≈ 45ms（`contexts` 仍读明细，仅覆盖有 context_window 的行）
   - 会话列表：由 `<data>/cache/session-metadata.json` 直接返回，不触发全量解析。

   **实现说明（014）**：报表与会话改读小时级聚合表（`usage_hourly`、
   `usage_session_hourly`、`usage_session_model_daily`），按受影响小时增量重建；
   搜索、"重试后成功"、具体状态、以及非小时/非天对齐的时间范围自动回退逐行查询以保证正确性。

## 5. 回归出口标准

- `pytest` 与 `vitest` 全绿，`pnpm lint` 无新增告警。
- §3 的固定样例在四个面全部一致。
- §4.1–4.7 全部通过（或记录未通过项与原因）。
- `specs/009-product-functional-reference/spec.md` 的 §5.1.3（日界线）、§5.1.4（总请求）、
  §10.3（固定样例）已同步更新。
