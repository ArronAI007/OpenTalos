/**
 * Request detail table columns.
 *
 * Every key maps to exactly one field, so a column can never render the same
 * value twice (011 FR-010..FR-012). "发送模型" is intentionally absent: the
 * ledger only stores the requested and the resolved model. Embedding calls add
 * explicit protocol and usage-source columns (021).
 */
export interface UsageColumn {
  key: string;
  label: string;
}

export const REQUEST_COLUMNS: UsageColumn[] = [
  { key: "created_at", label: "时间" },
  { key: "client_name", label: "Agent" },
  { key: "model", label: "模型" },
  { key: "provider", label: "Provider" },
  { key: "account_name", label: "账号" },
  { key: "protocol", label: "入口/协议" },
  { key: "usage_estimated", label: "用量来源" },
  { key: "reasoning_effort", label: "推理强度" },
  { key: "input_tokens", label: "输入" },
  { key: "output_tokens", label: "输出" },
  { key: "cache_write_tokens", label: "缓存写入" },
  { key: "cached_tokens", label: "缓存读取" },
  { key: "cache_hit_rate", label: "命中率" },
  { key: "cost_usd", label: "费用" },
  { key: "ttft_ms", label: "首字耗时" },
  { key: "duration_ms", label: "耗时" },
  { key: "speed", label: "速度" },
  { key: "status", label: "状态" },
];
