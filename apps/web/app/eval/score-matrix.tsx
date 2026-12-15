"use client";

import type {
  AgentEvalMatrixCell,
  AgentEvalMatrixRow,
  AgentEvalMatrixTarget,
} from "@/lib/agenteval-api";
import {
  formatMatrixMetric,
  matrixBestByRow,
  matrixCellSummary,
  matrixCsvAll,
} from "@/lib/eval-matrix";
import styles from "./llm-eval.module.css";

function scoreTone(cell: AgentEvalMatrixCell | undefined): string {
  if (!cell) return "";
  if (cell.score >= 75) return styles.scoreHigh;
  if (cell.score >= 40) return styles.scoreMid;
  return styles.scoreLow;
}

function downloadCsv(
  rows: readonly AgentEvalMatrixRow[],
  targets: readonly AgentEvalMatrixTarget[]
): void {
  const csv = matrixCsvAll(rows, targets);
  const blob = new Blob(["\ufeff", csv], { type: "text/csv;charset=utf-8" });
  const url = URL.createObjectURL(blob);
  const link = document.createElement("a");
  link.href = url;
  link.download = "llm-eval-matrix.csv";
  document.body.append(link);
  link.click();
  link.remove();
  URL.revokeObjectURL(url);
}

/**
 * Organic lab ledger: rows are benchmarks, columns are models. All key
 * metrics live in ONE unified table — each cell shows the benchmark's own
 * 0-100 score plus sample coverage, average latency, tokens and failures
 * (no metric switcher, everything visible at once).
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
  const bestByRow = matrixBestByRow(rows, targets, "score");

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
        <span className={styles.panelMeta}>
          统一指标：分数 · 样本覆盖 · 平均耗时 · Token · 失败数
        </span>
        <div className={styles.matrixActions}>
          <span className={styles.panelMeta}>
            {rows.length} × {targets.length}
          </span>
          <button
            type="button"
            onClick={() => downloadCsv(rows, targets)}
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
                    const highlighted =
                      cell !== undefined && cell.score === best;
                    const summary = cell
                      ? matrixCellSummary(cell, row.task_count).join(" · ")
                      : "";
                    return (
                      <td
                        key={target.key}
                        className={styles.matrixValueCell}
                        title={
                          cell
                            ? `分数 ${cell.score.toFixed(2)} · ${summary}`
                            : undefined
                        }
                      >
                        {cell ? (
                          <span
                            className={`${styles.cellValue} ${scoreTone(cell)} ${
                              highlighted ? styles.bestCell : ""
                            }`}
                          >
                            {formatMatrixMetric(cell, "score")}
                            {summary && (
                              <span className={styles.secondaryMetric}>
                                {summary}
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
        每格统一展示：分数（粗体为该行最高分）· 样本覆盖（已评/总题数，官方成绩为样本数）·
        平均耗时 · Token · 失败数。每个 Benchmark 按各自官方计算逻辑折算为 0–100
        分数；本地分数与公开榜的差异通常来自抽样条数、few-shot/提示词、判分实现、模型版本与温度。
      </p>
    </div>
  );
}
