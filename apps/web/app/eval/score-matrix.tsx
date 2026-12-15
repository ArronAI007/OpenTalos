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

function scoreTone(cell: AgentEvalMatrixCell | undefined): string {
  if (!cell) return "";
  if (cell.score >= 75) return "bg-emerald-500/10";
  if (cell.score >= 40) return "bg-amber-500/10";
  return "bg-red-500/10";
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
 * Benchmark × model score matrix in the app's standard theme. All key metrics
 * live in ONE unified table: each cell shows the benchmark's own 0-100 score
 * (row maximum bold) plus sample coverage, average latency, tokens and
 * failures — no metric switcher.
 */
export function ScoreMatrix({
  rows,
  targets,
  selectedBenchmarkId,
  onSelectBenchmark,
  emptyTitle = "矩阵还没有结果",
  emptyHint = "选择至少一个已导入任务的 Benchmark 和一个可用模型，运行后会在这里生成二维分数表。",
}: {
  rows: AgentEvalMatrixRow[];
  targets: AgentEvalMatrixTarget[];
  selectedBenchmarkId?: string;
  onSelectBenchmark?: (benchmarkId: string) => void;
  emptyTitle?: string;
  emptyHint?: string;
}) {
  const bestByRow = matrixBestByRow(rows, targets, "score");

  if (rows.length === 0 || targets.length === 0) {
    return (
      <div
        data-testid="score-matrix-empty"
        className="mt-3 rounded-lg border border-dashed border-border bg-sidebar/40 p-4 text-sm text-text-secondary"
      >
        <strong className="block font-medium text-text">{emptyTitle}</strong>
        <span>{emptyHint}</span>
      </div>
    );
  }

  return (
    <div data-testid="score-matrix" className="mt-3">
      <div className="flex flex-wrap items-center justify-between gap-2 text-xs text-text-secondary">
        <span>统一指标：分数 · 样本覆盖 · 平均耗时 · Token · 失败数</span>
        <div className="flex items-center gap-2">
          <span>
            {rows.length} × {targets.length}
          </span>
          <button
            type="button"
            onClick={() => downloadCsv(rows, targets)}
            className="rounded-lg border border-border px-2 py-1 hover:bg-sidebar"
          >
            导出 CSV
          </button>
        </div>
      </div>

      <div className="mt-2 overflow-x-auto rounded-lg border border-border">
        <table className="w-full min-w-[640px] border-collapse text-left text-sm">
          <thead className="bg-sidebar/50 text-xs text-text-secondary">
            <tr className="border-b border-border">
              <th className="px-3 py-2 font-medium">Benchmark</th>
              {targets.map((target) => (
                <th
                  key={target.key}
                  className="px-3 py-2 text-right align-bottom font-medium"
                  title={target.detail}
                >
                  <span className="block max-w-[200px] truncate text-text">
                    {target.label}
                  </span>
                  <span className="block max-w-[200px] truncate text-[10px] font-normal">
                    {target.detail}
                  </span>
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
                  className={`border-b border-border/60 last:border-b-0 ${
                    row.id === selectedBenchmarkId ? "bg-sidebar/60" : ""
                  }`}
                >
                  <td className="px-3 py-2 align-top">
                    <button
                      type="button"
                      onClick={() => onSelectBenchmark?.(row.id)}
                      className="text-left"
                    >
                      <span className="block font-medium">{row.name}</span>
                      <span className="block text-[11px] text-text-secondary">
                        {row.metric} (%) · {row.category}
                        {row.score_method ? ` · ${row.score_method}` : ""}
                      </span>
                    </button>
                  </td>
                  {targets.map((target) => {
                    const cell = row.cells[target.key];
                    if (!cell) {
                      return (
                        <td
                          key={target.key}
                          className="px-3 py-2 text-right align-top text-text-secondary"
                        >
                          —
                        </td>
                      );
                    }
                    const summary = matrixCellSummary(
                      cell,
                      row.task_count ?? 0
                    ).join(" · ");
                    return (
                      <td
                        key={target.key}
                        className="px-3 py-2 text-right align-top tabular-nums"
                        title={`分数 ${cell.score.toFixed(2)} · ${summary}`}
                      >
                        <span
                          className={`inline-block rounded px-1.5 py-0.5 text-sm ${scoreTone(
                            cell
                          )} ${
                            cell.score === best
                              ? "font-semibold text-text"
                              : "font-medium text-text"
                          }`}
                        >
                          {formatMatrixMetric(cell, "score")}
                        </span>
                        <span className="block text-[10px] leading-snug text-text-secondary">
                          {summary}
                        </span>
                      </td>
                    );
                  })}
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
      <p className="mt-2 text-[11px] leading-relaxed text-text-secondary">
        每格统一展示：分数（粗体为该行最高分）· 样本覆盖（已评/总题数，官方成绩为样本数）·
        平均耗时 · Token · 失败数。每个 Benchmark 按各自官方计算逻辑折算为 0–100
        分数；本地分数与公开榜的差异通常来自抽样条数、few-shot/提示词、判分实现、模型版本与温度。
      </p>
    </div>
  );
}
