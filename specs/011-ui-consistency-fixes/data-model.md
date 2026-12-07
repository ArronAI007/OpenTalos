# Data Model — 会话与用量界面一致性修复

**原则**：不改表结构、不加迁移。变更集中在三类"派生数据"：会话列表响应字段、本地外观缓存、继续命令映射。

## 1. 本地会话条目（`GET /api/local-sessions` 的 `sessions[]`）

现有字段不变，新增/明确两个：

| 字段 | 类型 | 本次语义 |
|---|---|---|
| `source` | `codex` \| `claude-code` \| `pi` \| `dsh` \| `workbuddy` | 会话来源（决定继续命令） |
| `session_id` | string | 会话 id（与来源共同构成唯一键） |
| `cwd` | string \| null | 工作目录（继续命令使用） |
| `user_message_count` | number | 轮数 |
| `tokens` | **number \| null** | 账本中该会话（`source='session'`）的 `SUM(input+output)`；无记录为 `null` |
| `tokens_missing` | **boolean**（新增） | `true` 表示账本无该会话用量，界面显示"未知" |

**唯一键**：`(source_label, session_id)`，其中 `source_label` 来自 `_SOURCE_NAMES`。

### 派生规则

```text
tokens = Σ(input_tokens + output_tokens)   -- 不含缓存，与 010 会话页默认口径一致
tokens_missing = tokens 为空（账本无行）
界面展示 = tokens == null ? "未知" : 格式化数字
```

### 校验

- `tokens >= 0`；`tokens_missing === (tokens == null)`。
- 会话文件不存在 → 不出现在列表（Token 随之消失，不留孤儿行）。
- 同一会话多次扫描导入 → 账本按 `id` 去重（`INSERT OR IGNORE`），聚合不重复。

## 2. 会话 Token 聚合视图（只读，不落库）

`GatewayRequestLog.session_tokens_by_session()` 返回 `dict[(client_name, session_id) -> int]`：

```sql
SELECT client_name, session_id, SUM(input_tokens + output_tokens) AS tokens
FROM gateway_requests
WHERE source = 'session' AND parent_request_id IS NULL AND session_id IS NOT NULL
GROUP BY client_name, session_id
```

- 不含缓存读写（与会话页「不含缓存」一致）。
- 失败行 Token 为 0，不影响合计。

## 3. 继续命令映射（纯前端常量）

| `source` | 命令模板 | 备注 |
|---|---|---|
| `codex` | `cd '<cwd>' && codex resume <id>` | |
| `claude-code` | `cd '<cwd>' && claude --resume <id>` | |
| `pi` | `cd '<cwd>' && pi --session <id>` | 按 id 继续（`--resume` 是交互式选择器） |
| `dsh` | — | 本机无可执行文件，返回 unsupported |
| `workbuddy` | — | 同上 |
| 其他 | — | unsupported |

`cwd` 为空 → 省略 `cd` 段；`cwd` 中的单引号按 shell 规则转义（`'` → `'\''`）。

## 4. 外观本地缓存（localStorage `opentalos.appearance.v1`）

```jsonc
{
  "v": 1,
  "theme": "system | light | dark",
  "language": "zh | en",
  "accent": "",              // 空 = 默认主题色
  "text_size": "small | normal | large",
  "ui_font": "",
  "code_font": "",
  "wallpaper": "",           // 空 = 无壁纸
  "reduce_motion": false,
  "contrast": "system | more | default"
}
```

| 规则 | 行为 |
|---|---|
| 缺少 `v` 或 `v !== 1` | 视为损坏，删除并回退默认 |
| 任一字段类型不符 | 同上 |
| 读取抛异常（隐私模式） | 静默使用默认值 |
| 服务端设置到达 | 覆盖应用并回写缓存 |

**与应用结果的关系**：缓存只影响"首屏用哪套外观"，最终以服务端设置为准（与服务端一致时无视觉变化）。

## 5. 请求明细列（展示层，无存储）

| 列 | 数据源 | 本次变化 |
|---|---|---|
| 请求模型 | `model_requested` | 保留 |
| ~~发送模型~~ | ~~`model_requested`~~ | **删除**（无独立数据源） |
| 实际模型 | `model_resolved` | 保留 |

## 6. 与 009 的关系

- 009 §3.4.3 的"列表 Token"由 FR-001 落地，口径与 §5.1.6「不含缓存」一致。
- 009 §3.4.3 的"继续命令"由 FR-006/FR-007 落地；DSH/WorkBuddy 的 CLI 若后续确认，只需扩展映射表，不改结构。
