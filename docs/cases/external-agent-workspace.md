# 使用案例：把本机多个外部 Agent 收进一个工作区

## 背景 / 问题

本机可能同时安装了 Codex、Claude Code、Pi、DSH 等 Agent。每个 Agent 有自己的历史目录和恢复命令；问题是：

- 查历史会话要在不同终端/目录里来回找；
- 想恢复某个任务时很难想起对应命令；
- 想比较不同 Agent/模型的执行效果缺少统一入口。

## 方案

用 OpenTalos 的**外部 Agent 发现与本地会话聚合 + 评估/运行观测**：

- `/agents`：发现本机外部 Agent 与配置平台；
- `/conversations`：按 Agent 筛选/搜索历史会话、查看最近轮次、复制原生恢复命令；
- `/runs` / `/eval`：查看运行 Trace 与评估对比。

## 操作步骤

1. 确认本机已安装至少一个受支持的 Agent（如 `codex`、`claude`、`pi`），并已有至少一次历史会话。
2. 打开 `/agents` 查看外部 Agent 发现结果；如需要修改其配置，使用应用内的事务编辑（修改前备份、失败回滚），不要手工破坏原生配置。
3. 打开 `/conversations`：
   - 按 Agent 过滤或搜索标题/项目路径；
   - 打开会话查看最近轮次与元信息；
   - 复制页面给出的原生恢复命令，在终端粘贴继续原会话。
4. 如需评估不同模型/Agent：在 `/eval` 创建任务用例并运行，查看评分报告；在 `/runs` 查看运行轨迹。
5. 可选：在 `/skills` 或 `/mcp` 添加工具，让内置 Agent 也能复用外部能力。

## 预期结果

- 在 OpenTalos 内可统一检索和恢复多个外部 Agent 的历史会话；
- 应用内配置修改具有备份/回滚保护，失败不污染原配置；
- 评估/运行记录可本地查看，不依赖外部托管服务。

## 延伸阅读

- [../workflows/external-agent.md](../workflows/external-agent.md)
- [../workflows/eval-observability.md](../workflows/eval-observability.md)
- [../privacy.md](../privacy.md)
