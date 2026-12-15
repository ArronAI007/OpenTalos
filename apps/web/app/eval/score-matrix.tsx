"use client";

import { useState } from "react";

import type {
  AgentEvalMatrixCell,
  AgentEvalMatrixRow,
  AgentEvalMatrixTarget,
} from "@/lib/agenteval-api";
import {
  MATRIX_METRICS,
  formatMatrixLatency,
  formatMatrixMetric,
  formatMatrixTokens,
  matrixBestByRow,
  matrixCsv,
  matrixMetricNumber,
  matrixMetricOption,
  type EvalMatrixMetric,
} from "@/lib/eval-matrix";
import styles from "./llm-eval.module.css";

function scoreTone(cell: AgentEvalMatrixCell | undefined): string {
  if (!cell) return "";
  if (cell.score >= 75) return styles.scoreHigh;
  if (cell.score >= 40) return styles.scoreMid;
  return styles.scoreLow;
}

function secondaryText(cell: AgentEvalMatrixCell): string {
  const parts: string[] = [];
  if (typeof cell.passed === "number") parts.push(`通过 ${cell.passed}`);
  if (typeof cell.failed === "number") parts.push(`失败 ${cell.failed}`);
  if (typeof cell.avg_latency_ms === "number") {
    parts.push(formatMatrixLatency(cell.avg_latency_ms));
  }
  if (typeof cell.total_tokens === "number") {
    parts.push(`${formatMatrixTokens(cell.total_tokens)} tok`);
  }
  return parts.join(" · ");
}

function downloadCsv(
  rows: readonly AgentEvalMatrixRow[],
  targets: readonly AgentEvalMatrixTarget[],
  metric: EvalMatrixMetric
): void {
  const csv = matrixCsv(rows, targets, metric);
  const blob = new Blob(["\ufeff", csv], { type: "text/csv;charset=utf-8" });
  const url = URL.createObjectURL(blob);
  const link = document.createElement("a");
  link.href = url;
  link.download = `llm-eval-${metric}-matrix.csv`;
  document.body.append(link);
  link.click();
  link.remove();
  URL.revokeObjectURL(url);
}

/**
 * Organic lab ledger: rows are benchmarks, columns are models. The selected
 * metric drives the full grid; score view keeps important secondary metrics
 * directly inside each cell instead of hiding them in hover-only tooltips.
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
  const [metric, setMetric] = useState<EvalMatrixMetric>("score");
  const activeMetric = matrixMetricOption(metric);
  const bestByRow = matrixBestByRow(rows, targets, metric);

  if (rows.length === 0 || targets.length === 0) {
    return (
      <div className={styles.emptyMatrix} data-testid="score-matrix-empty">
        <strong>矩阵还没有结果</strong>
        <span>
          选择至少一个已导入任务的 Benchmark 和一个可用模型，运行后会在这里生成二维分数表。
        </span>
      </div>
    );
  }

  return (
    <div data-testid="score-matrix">
      <div className={styles.matrixToolbar}>
        <div className={styles.metricTabs} role="group" aria-label="矩阵指标">
          {MATRIX_METRICS.map((option) => (
            <button
              key={option.key}
              type="button"
              aria-pressed={metric === option.key}
              title={option.hint}
              onClick={() => setMetric(option.key)}
              className={`${styles.metricTab} ${
                metric === option.key ? styles.metricTabActive : ""
              }`}
            >
              {option.label}
            </button>
          ))}
        </div>
        <div className={styles.matrixActions}>
          <span className={styles.panelMeta}>
            {rows.length} × {targets.length}
          </span>
          <button
            type="button"
            onClick={() => downloadCsv(rows, targets, metric)}
            className={styles.secondaryButton}
          >
            导出 CSV
          </button>
        </div>
      </div>

      <div className={styles.matrixScroll}>
        <table className={styles.matrixTable}>
          <thead>
            <tr>
              <th>Benchmark</th>
              {targets.map((target) => (
                <th key={target.key} title={target.detail}>
                  <span className={styles.matrixTargetLabel}>{target.label}</span>
                  <span className={styles.matrixTargetDetail}>{target.detail}</span>
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {rows.map((row) => {
              const best = bestByRow.get(row.id);
              return (
                <tr
                  key={row.id}
                  className={
                    row.id === selectedBenchmarkId ? styles.matrixRowSelected : ""
                  }
                >
                  <td>
                    <button
                      type="button"
                      onClick={() => onSelectBenchmark?.(row.id)}
                      className={styles.matrixRowButton}
                    >
                      <span className={styles.matrixRowName}>{row.name}</span>
                      <span className={styles.matrixRowMeta}>
                        {row.metric} (%) · {row.category} · {row.task_count} 题
                      </span>
                    </button>
                  </td>
                  {targets.map((target) => {
                    const cell = row.cells[target.key];
                    const value = matrixMetricNumber(cell, metric);
                    const highlighted = value !== null && value === best;
                    const secondary = cell && metric === "score"
                      ? secondaryText(cell)
                      : "";
                    return (
                      <td
                        key={target.key}
                        className={styles.matrixValueCell}
                        title={
                          cell
                            ? `分数 ${cell.score.toFixed(2)} · ${
                                cell.samples ?? 0
                              } 样本 · 平均耗时 ${formatMatrixLatency(
                                cell.avg_latency_ms
                              )} · Token ${formatMatrixTokens(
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
                          <span
                            className={`${styles.cellValue} ${
                              metric === "score" ? scoreTone(cell) : ""
                            } ${highlighted ? styles.bestCell : ""}`}
                          >
                            {formatMatrixMetric(cell, metric)}
                            {secondary && (
                              <span className={styles.secondaryMetric}>
                                {secondary}
                              </span>
                            )}
                          </span>
                        ) : (
                          <span className={styles.cellValue}>—</span>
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
      <p className={styles.matrixCaption}>
        当前显示：{activeMetric.label} · {activeMetric.hint} ·
        {activeMetric.lowerIsBetter ? " 数值越低越好" : " 数值越高越好"}
      </p>
    </div>
  );
}
