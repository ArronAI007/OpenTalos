# Quickstart — 验证「会话与用量界面一致性修复」

**目标**：用可复现步骤证明 16 条 FR / 6 条 SC。除手工 UI 检查外均可自动化。

## 1. 前置

```bash
cd /Users/arron/Desktop/ArronAI007/OpenTalos
uv sync --all-groups            # 已初始化可跳过
cd apps/web && pnpm install     # 已初始化可跳过
```

需要至少一个本机会话日志（`~/.codex`、`~/.claude`、`~/.pi`、`~/.dsh`、`~/.workbuddy` 中存在其一即可）。

## 2. 自动化验证

```bash
# 后端：会话 Token 合并 + 账本聚合
.venv/bin/pytest -q tests/apps/api/test_local_sessions_usage.py \
                    tests/apps/api/test_local_session_routes.py \
                    tests/gateway/test_request_log.py

# 前端：继续命令 / 外观缓存 / 面板行为
cd apps/web && pnpm test && pnpm lint
```

**通过标准**：0 failed；`tokens` 为 `null` 的会话在组件测试中渲染为"未知"。

## 3. 场景验证

### 3.1 会话列表 Token（FR-001..005，SC-001/002）

1. 打开 `/usage` → 会话，记录任一高用量会话的 Token（不含缓存）。
2. 打开左侧「会话」→ 同来源标签，找到同一会话。
   - 期望：Token 数值与步骤 1 的「不含缓存」一致。
3. 找一个旧会话（日志无 usage 字段）。
   - 期望：显示"未知"，不是 0。
4. 清空账本中的会话导入（或使用全新数据目录）后刷新列表。
   - 期望：全部显示"未知"，并有"会话用量索引尚未完成"的说明。
5. 切换来源标签（Codex / Claude Code / Pi / DSH / WorkBuddy）。
   - 期望：同名 id 的不同来源各自显示自己的 Token。

### 3.2 继续命令（FR-006..009，SC-003）

1. 打开一个 Codex 会话详情 → 复制继续命令。
   - 期望：`cd '<cwd>' && codex resume <id>`。
2. 同样检查 Claude Code（`claude --resume`）与 Pi（`pi --session`）。
3. 打开一个 DSH 或 WorkBuddy 会话详情。
   - 期望：显示"该来源暂不支持一键继续"，有复制会话文件路径的入口，**没有** `pi --resume` 命令。
4. 在用量 → 会话 → 最近会话里点击"继续"。
   - 期望：命令与步骤 1–3 完全一致（同一套映射）。
5. 选一个 `cwd` 为空的会话。
   - 期望：命令省略 `cd` 段并提示"会话未记录工作目录"。

### 3.3 请求明细列（FR-010..012，SC-004）

1. 打开 `/usage` → 请求。
   - 期望：表头中不存在"发送模型"；"请求模型"与"实际模型"取值不同时能看出差异。
2. 用模型下拉筛选。
   - 期望：筛选依据与"实际模型"列一致。

### 3.4 外观冷启动（FR-013..016，SC-005/006）

1. 设置 → 常规：改强调色、字号=大、界面字体、壁纸 URL，打开"减少动画"，对比度=增强；主题=深色、语言=English。
2. 完全退出应用（不是刷新），直接启动到 `/usage`。
   - 期望：首屏即为深色 + 英文 + 自定义强调色/字号/字体/壁纸；无白闪、无逐项跳变。
3. 重复直接启动到 `/agents`、`/conversations`。
   - 期望：结果一致。
4. 断开设置服务（或让 `/api/settings` 返回 500）后冷启动。
   - 期望：仍使用上一次的本地缓存外观，页面正常渲染，控制台无未捕获异常。
5. 隐私模式下清空 localStorage 后启动。
   - 期望：使用默认外观，功能正常。

## 4. 回归出口标准

- §2 两组测试全绿，`pnpm lint` 无新增告警。
- §3.1–3.4 全部通过，或记录未通过项与原因。
- 009 §3.4.3 的"列表 Token / 继续命令"两行与实际行为一致（与 `013-reference-doc-alignment` 的校验联动）。
