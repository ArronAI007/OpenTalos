import type {
  AgentEvalMatrixCell,
  AgentEvalMatrixRow,
  AgentEvalMatrixTarget,
} from "./agenteval-api";

export type EvalMatrixMetric =
  | "score"
  | "latency"
  | "tokens"
  | "failures"
  | "samples";

export interface MatrixMetricOption {
  key: EvalMatrixMetric;
  label: string;
  hint: string;
  lowerIsBetter: boolean;
}

export const MATRIX_METRICS: readonly MatrixMetricOption[] = [
  {
    key: "score",
    label: "分数",
    hint: "按该 Benchmark 的官方规则折算为 0–100",
    lowerIsBetter: false,
  },
  {
    key: "latency",
    label: "平均耗时",
    hint: "每个样本的平均模型响应耗时",
    lowerIsBetter: true,
  },
  {
    key: "tokens",
    label: "Token",
    hint: "每条运行累计消耗的 Token",
    lowerIsBetter: true,
  },
  {
    key: "failures",
    label: "失败数",
    hint: "答错、超时和运行错误的总数",
    lowerIsBetter: true,
  },
  {
    key: "samples",
    label: "样本数",
    hint: "参与评分或官方成绩声明的样本数",
    lowerIsBetter: false,
  },
];

export function matrixMetricOption(
  metric: EvalMatrixMetric
): MatrixMetricOption {
  return MATRIX_METRICS.find((item) => item.key === metric) ?? MATRIX_METRICS[0];
}

export function formatMatrixLatency(value: number | null | undefined): string {
  if (typeof value !== "number") return "—";
  if (value < 1000) return `${Math.round(value)}ms`;
  return `${(value / 1000).toFixed(1)}s`;
}

export function formatMatrixTokens(value: number | null | undefined): string {
  if (typeof value !== "number") return "—";
  if (value >= 1_000_000) return `${(value / 1_000_000).toFixed(1)}m`;
  if (value >= 1000) return `${(value / 1000).toFixed(1)}k`;
  return String(value);
}

export function matrixFailureCount(
  cell: AgentEvalMatrixCell
): number | null {
  if (typeof cell.failed === "number") return cell.failed;
  const parts = [cell.incorrect, cell.timeouts, cell.errors].filter(
    (value): value is number => typeof value === "number"
  );
  return parts.length > 0 ? parts.reduce((sum, value) => sum + value, 0) : null;
}

export function matrixMetricNumber(
  cell: AgentEvalMatrixCell | undefined,
  metric: EvalMatrixMetric
): number | null {
  if (!cell) return null;
  if (metric === "score") return cell.score;
  if (metric === "latency") return cell.avg_latency_ms ?? null;
  if (metric === "tokens") return cell.total_tokens ?? null;
  if (metric === "failures") return matrixFailureCount(cell);
  return cell.samples;
}

export function formatMatrixMetric(
  cell: AgentEvalMatrixCell | undefined,
  metric: EvalMatrixMetric
): string {
  const value = matrixMetricNumber(cell, metric);
  if (value === null) return "—";
  if (metric === "score") return value.toFixed(1);
  if (metric === "latency") return formatMatrixLatency(value);
  if (metric === "tokens") return formatMatrixTokens(value);
  return String(Math.round(value));
}

export function matrixBestByRow(
  rows: readonly AgentEvalMatrixRow[],
  targets: readonly AgentEvalMatrixTarget[],
  metric: EvalMatrixMetric
): Map<string, number> {
  const lowerIsBetter = matrixMetricOption(metric).lowerIsBetter;
  const best = new Map<string, number>();
  for (const row of rows) {
    const values = targets
      .map((target) => matrixMetricNumber(row.cells[target.key], metric))
      .filter((value): value is number => value !== null);
    if (values.length === 0) continue;
    best.set(row.id, lowerIsBetter ? Math.min(...values) : Math.max(...values));
  }
  return best;
}

function csvCell(value: string | number | null | undefined): string {
  const text = value === null || value === undefined ? "" : String(value);
  return /[",\r\n]/.test(text) ? `"${text.replaceAll('"', '""')}"` : text;
}

/** Export the currently visible Benchmark × model matrix as a CSV table. */
export function matrixCsv(
  rows: readonly AgentEvalMatrixRow[],
  targets: readonly AgentEvalMatrixTarget[],
  metric: EvalMatrixMetric
): string {
  const header = [
    "Benchmark",
    "Metric",
    "Category",
    ...targets.map((target) => target.label),
  ];
  const lines = rows.map((row) => [
    csvCell(row.name),
    csvCell(row.metric),
    csvCell(row.category),
    ...targets.map((target) => {
      const cell = row.cells[target.key];
      const value = matrixMetricNumber(cell, metric);
      return value === null ? "" : csvCell(formatMatrixMetric(cell, metric));
    }),
  ]);
  return [header.map(csvCell).join(","), ...lines.map((line) => line.join(","))]
    .join("\r\n");
}


/** Sample coverage shown in the unified cell: scored / total tasks for runs. */
export function matrixSampleCoverage(
  cell: AgentEvalMatrixCell,
  taskCount: number
): string {
  if (typeof cell.samples !== "number") return "—";
  if (cell.source !== "official" && taskCount > 0) {
    return `${cell.samples}/${taskCount}`;
  }
  return String(cell.samples);
}

/**
 * All key metrics for one cell, rendered together under the score in the
 * unified matrix table (no metric switcher).
 */
export function matrixCellSummary(
  cell: AgentEvalMatrixCell,
  taskCount: number
): string[] {
  const parts: string[] = [`样本 ${matrixSampleCoverage(cell, taskCount)}`];
  if (typeof cell.avg_latency_ms === "number") {
    parts.push(`耗时 ${formatMatrixLatency(cell.avg_latency_ms)}`);
  }
  if (typeof cell.total_tokens === "number") {
    parts.push(`Token ${formatMatrixTokens(cell.total_tokens)}`);
  }
  const failures = matrixFailureCount(cell);
  if (failures !== null && failures > 0) parts.push(`失败 ${failures}`);
  if (cell.source === "official") parts.push("官方成绩");
  return parts;
}

/** Export the whole unified matrix: every metric per target in one CSV. */
export function matrixCsvAll(
  rows: readonly AgentEvalMatrixRow[],
  targets: readonly AgentEvalMatrixTarget[]
): string {
  // Tidy one-row-per-(benchmark, model) layout: every metric has its own
  // explicit column, so exporting never produces ambiguous interleaved
  // "model A metrics, model B metrics" columns.
  const header = [
    "Benchmark",
    "指标",
    "分类",
    "模型",
    "模型说明",
    "来源",
    "分数",
    "样本数",
    "总任务数",
    "样本覆盖",
    "平均耗时(ms)",
    "Token",
    "失败数",
    "超时数",
    "错误数",
    "答错数",
  ];
  const lines: string[] = [];
  for (const row of rows) {
    for (const target of targets) {
      const cell = row.cells[target.key];
      if (!cell) continue;
      const coverage = matrixSampleCoverage(cell, row.task_count ?? 0);
      const values: Array<string | number | null | undefined> = [
        row.name,
        row.metric,
        row.category,
        target.label,
        target.detail ?? "",
        cell.source === "official" ? "官方成绩" : "本次运行",
        formatMatrixMetric(cell, "score"),
        cell.samples ?? "",
        row.task_count ?? "",
        coverage,
        cell.avg_latency_ms ?? "",
        cell.total_tokens ?? "",
        matrixFailureCount(cell) ?? "",
        cell.timeouts ?? "",
        cell.errors ?? "",
        cell.incorrect ?? "",
      ];
      lines.push(values.map(csvCell).join(","));
    }
  }
  return [header.map(csvCell).join(","), ...lines].join("\r\n");
}

/** Split matrix columns into official (published) scores vs local runs. */
export function matrixTargetsBySource(
  targets: readonly AgentEvalMatrixTarget[]
): { official: AgentEvalMatrixTarget[]; local: AgentEvalMatrixTarget[] } {
  return {
    official: targets.filter((target) => target.kind === "official"),
    local: targets.filter((target) => target.kind !== "official"),
  };
}

/** Keep only matrix rows that have at least one cell among `targets`. */
export function matrixRowsWithCells(
  rows: readonly AgentEvalMatrixRow[],
  targets: readonly AgentEvalMatrixTarget[]
): AgentEvalMatrixRow[] {
  return rows.filter((row) =>
    targets.some((target) => target.key in row.cells)
  );
}
