# Phase 0 Research — 需求基线文档与实现对齐

**结论**：无 NEEDS CLARIFICATION；方案只依赖标准库，且与仓库既有校验脚本风格一致。

## R1 — 路由提取

**Decision**: 扫描 `apps/api/*.py`：
1. 先用 `APIRouter(prefix="…")` 记录每个文件的挂载前缀；
2. 再收集 `@router.<method>("…")`，拼接为完整路径；
3. 额外收集 `@app.<method>("…")`（`main.py` 里的直挂路由）。

方法信息保留（`GET /x` ≠ `POST /x`），但**文档未写方法时只校验路径存在**。

**Rationale**: 静态扫描无需启动 FastAPI，速度 < 1s；与 `scripts/check_core_boundary.py` 的做法一致。

**Alternatives considered**:
- 启动 app 用 `app.routes` 读取 → 会触发真实数据目录与依赖初始化，CI 不适合；被拒。
- 维护一份手写路由清单 → 又一处会漂移的真相源；被拒。

## R2 — 通配与占位符匹配

**Decision**:
- `*` 视为"零或多段"：`/api/m7/privacy/*` 展开为前缀匹配 `/api/m7/privacy/`；
- `{id}` / `{source}` / `<task_id>` 视为单段占位符，匹配任意非空段；
- 通配**不得**用于掩盖缺失：通配所在前缀下至少要有 1 条真实路由，否则报错；
- 文档中以 `、` 分隔的多路径逐条校验。

**Rationale**: 009 §10.1 大量使用 `*` 与 `{id}`；若允许"前缀下 0 条也算过"，就退化成假校验。

**Alternatives considered**: 只做字面量匹配 → 大量合法条目误报；被拒。

## R3 — 表名提取

**Decision**: 从 §7.4 的 ```text 代码块读取表名（`/` 分隔或换行），与仓库中
`CREATE TABLE IF NOT EXISTS <name>` 的集合比对；文档允许标注可选表（如外部服务表），
以注释 `<!-- external -->` 排除。

**Rationale**: 表名定义全部在 Python 字符串常量里，静态扫描即可；不必依赖 `.data/chat.db` 是否存在。

**Alternatives considered**: 连真实 SQLite 校验 → 开发机可能没有 `chat.db`，CI 也不该造数据；被拒。

## R4 — 退出码与输出

**Decision**:
- 一致 → 退出 0，打印 `OK: N api paths, M tables`；
- 不一致 → 退出 1，逐行打印 `specs/009-.../spec.md:LINE: missing <path>`，最后打印计数；
- 文件缺失/章节缺失 → 退出 2，打印原因（区别于"发现漂移"）。

**Rationale**: 退出码区分"漂移"与"脚本无法运行"，CI 与本地都能据此判断。

**Alternatives considered**: 全部退出 1 → 无法区分环境问题与真实漂移；被拒。

## R5 — 与 009 的耦合边界

**Decision**: 脚本只依赖两个锚点字符串：`## 10.1 左侧栏` 与 `## 10.2`、`# 7.4 存储` 与下一节标题。
锚点缺失时按 R4 退出 2，并提示"文档结构已变，请更新脚本锚点"。

**Rationale**: 比全文扫描稳定；文档结构调整时明确失败，而不是静默跳过。

**Alternatives considered**: 正则全文抓 `/api/…` → 会把正文示例也算进去，误报多；被拒。

## R6 — CI 接入

**Decision**: 先提供脚本 + pytest；CI 接入作为 follow-up（仓库当前仅发布工作流，无 PR 流水线）。
在 `specs/013/quickstart.md` 写明本地运行命令，tasks 中保留"接入 CI"独立任务。

**Rationale**: 没有现成 PR CI 可挂；先让脚本可用并纳入测试，避免为本次改工作流。
