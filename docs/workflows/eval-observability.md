# Workflow: 评估与观测演示

目标：展示 OpenTalos 的 Agent 评估、纯 LLM Benchmark、用量/成本与 Trace 观测，作为开源差异化演示。

## 步骤

1. 配置至少一个可用 Chat 模型（可用 Mock 模式体验流程；真实评估建议配置真实模型）。
2. **Agent 评估**：打开 `/eval`（默认 `scope=agent`）：
   - 新建测试用例（任务指令 + 可选参考答案）；
   - 启动评估，查看 LLM judge 评分的正确性/完整性/清晰度与通过率；
   - 在报告中查看每个用例的回复与评语。
3. **纯 LLM Benchmark**：打开 `/eval?scope=llm`：
   - 选择内置 benchmark（如 MMLU/GSM8K/HellaSwag/ARC/TruthfulQA/WinoGrande/HumanEval，按页面支持情况）；
   - 选择模型端点并运行，查看 pass rate、延迟与 Token 对比。
4. **观测**：打开 `/usage`、`/runs` 与 `/gateway`：
   - 查看请求账本、按模型/账号/时间的 Token 与成本；
   - 查看运行 Trace/报告并导出（CSV/JSON/HTML，按页面支持）。
5. 确认导出文件包含模型、请求数、Token、费用等字段，便于演示/复盘。

## 预期结果

- 可生成并查看 Agent 评估与 LLM Benchmark 报告；
- `/usage` 与请求详情能对应到评估/对话产生的调用；
- 导出结果可复现用于说明模型差异。

## 失败排查

- 评估失败：检查模型配置/Key/超时设置；确认 `agenteval` 服务由 `start.sh` 启动；
- Benchmark 数据集缺失：按页面提示导入公开数据集或检查网络；
- 用量为 0：确认请求经过本地 Gateway/账本（而非绕过平台直连上游）。
