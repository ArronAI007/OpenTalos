"use client";

import { useState } from "react";

import type {
  AgentEvalMatrixCell,
  AgentEvalMatrixTarget,
  AgentEvalMatrixRow,
} from "@/lib/agenteval-api";

type MatrixMetric = "score" | "latency" | "tokens" | "samples";

function formatScore(value: number): string {
  return value.toFixed(1);
}

function formatLatency(value: number | null | undefined): string {
  if (typeof value !== "number") return "—";
  if (value < 1000) return `${Math.round(value)}ms`;
  return `${(value / 1000).toFixed(1)}s`;
}

function formatTokens(value: number | null | undefined): string {
  if (typeof value !== "number") return "—";
  if (value >= 1000) return `${(value / 1000).toFixed(1)}k`;
  return String(value);
}

function primaryValue(
  cell: AgentEvalMatrixCell | undefined,
  metric: MatrixMetric
): string {
  if (!cell) return "—";
  if (metric === "score") return formatScore(cell.score);
  if (metric === "latency") return formatLatency(cell.avg_latency_ms);
  if (metric === "tokens") return formatTokens(cell.total_tokens);
  return typeof cell.samples === "number" ? String(cell.samples) : "—";
}

function primaryNumber(
  cell: AgentEvalMatrixCell | undefined,
  metric: MatrixMetric
): number | null {
  if (!cell) return null;
  if (metric === "score") return cell.score;
  if (metric === "latency") {
    return typeof cell.avg_latency_ms === "number" ? cell.avg_latency_ms : null;
  }
  if (metric === "tokens") {
    return typeof cell.total_tokens === "number" ? cell.total_tokens : null;
  }
  return typeof cell.samples === "number" ? cell.samples : null;
}

/**
 * Industry-style benchmark × model matrix: rows are benchmarks, columns are
 * models/targets, every cell is the benchmark's own official-metric score
 * (0-100) with the row maximum in bold; secondary metrics (latency, tokens,
 * sample count) can be switched into the primary column or read from the tooltip.
 */
export function ScoreMatrix({
  rows,
  targets,
  selectedBenchmarkId,
  onSelectBenchmark,
}: {
  rows: AgentEvalMatrixRow[];
  targets: AgentEvalMatrixTarget[];
  selectedBenchmarkId?: string;
  onSelectBenchmark?: (benchmarkId: string) => void;
}) {
  const [metric, setMetric] = useState<MatrixMetric>("score");
  // The caller decides which rows/columns are in scope (e.g. multi-selected
  // benchmarks and models, or all benchmarks that already have scores).
  const visibleRows = rows;
  const visibleTargets = targets;
  if (visibleRows.length === 0 || visibleTargets.length === 0) {
    return (
      <p className="mt-3 text-sm text-text-secondary">
        还没有任何分数：运行评估或导入官方成绩后，这里会按 Benchmark × 模型列出分数。
      </p>
    );
  }
  const bestByRow = new Map<string, number>();
  for (const row of visibleRows) {
    const values = visibleTargets
      .map((target) => primaryNumber(row.cells[target.key], metric))
      .filter((value): value is number => value !== null);
    if (values.length > 0) {
      bestByRow.set(
        row.id,
        metric === "latency" ? Math.min(...values) : Math.max(...values)
      );
    }
  }
  const metricLabel = {
    score: "分数",
    latency: "平均耗时",
    tokens: "Token",
    samples: "样本数",
  }[metric];
  return (
    <div className="mt-3">
      <div className="flex flex-wrap items-center justify-end gap-2 text-xs text-text-secondary">
        <label className="flex items-center gap-1.5">
          显示指标
          <select
            value={metric}
            onChange={(event) => setMetric(event.target.value as MatrixMetric)}
            className="rounded-lg border border-border bg-surface px-2 py-1 text-text"
          >
            <option value="score">分数</option>
            <option value="latency">平均耗时</option>
            <option value="tokens">Token</option>
            <option value="samples">样本数</option>
          </select>
        </label>
      </div>
      <div className="overflow-x-auto">
        <table className="w-full min-w-[640px] border-collapse text-left text-sm">
          <thead>
            <tr className="border-b border-border text-xs text-text-secondary">
              <th className="py-2 pr-4 align-bottom">Benchmark</th>
              {visibleTargets.map((target) => (
                <th
                  key={target.key}
                  className="px-2 py-2 text-right align-bottom"
                  title={target.detail}
                >
                  <span className="block max-w-[190px] truncate font-medium text-text">
                    {target.label}
                  </span>
                  <span className="block max-w-[190px] truncate text-[10px] font-normal">
                    {target.detail}
                  </span>
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {visibleRows.map((row) => {
              const best = bestByRow.get(row.id);
              return (
                <tr
                  key={row.id}
                  className={`border-b border-border/60 ${
                    row.id === selectedBenchmarkId ? "bg-sidebar/60" : ""
                  }`}
                >
                  <td className="py-2 pr-4">
                    <button
                      type="button"
                      onClick={() => onSelectBenchmark?.(row.id)}
                      className="text-left"
                    >
                      <span className="block font-medium">{row.name}</span>
                      <span className="block text-[11px] text-text-secondary">
                        {row.metric} (%) · {row.category}
                      </span>
                    </button>
                  </td>
                  {visibleTargets.map((target) => {
                    const cell = row.cells[target.key];
                    const value = primaryNumber(cell, metric);
                    return (
                      <td
                        key={target.key}
                        className="px-2 py-2 text-right align-top tabular-nums"
                        title={
                          cell
                            ? `分数 ${cell.score.toFixed(2)} · ${
                                cell.samples ?? 0
                              } 样本 · 平均耗时 ${formatLatency(
                                cell.avg_latency_ms
                              )} · Token ${formatTokens(
                                cell.total_tokens
                              )} · ${
                                cell.source === "official"
                                  ? "官方成绩"
                                  : "本服务评分"
                              }`
                            : undefined
                        }
                      >
                        {cell ? (
                          <>
                            <span
                              className={
                                value !== null && value === best
                                  ? "font-semibold text-text"
                                  : "text-text"
                              }
                            >
                              {primaryValue(cell, metric)}
                            </span>
                            {metric === "score" &&
                              (cell.avg_latency_ms !== null &&
                              cell.avg_latency_ms !== undefined ||
                                cell.total_tokens !== null &&
                                  cell.total_tokens !== undefined) && (
                                <span className="block text-[10px] text-text-secondary">
                                  {formatLatency(cell.avg_latency_ms)} ·{" "}
                                  {formatTokens(cell.total_tokens)} tok
                                </span>
                              )}
                          </>
                        ) : (
                          <span className="text-text-secondary">—</span>
                        )}
                      </td>
                    );
                  })}
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
      <p className="mt-2 text-[11px] text-text-secondary">
        当前显示：{metricLabel} ·{" "}
        每个 Benchmark 按各自官方计算逻辑折算为 0–100 分数（Acc / pass@1 / Bug resolved / Success rate），粗体为该行最优值。
      </p>
    </div>
  );
}
