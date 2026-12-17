"use client";

import { useState } from "react";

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
  matrixFailureCount,
} from "@/lib/eval-matrix";

function scoreTone(cell: AgentEvalMatrixCell | undefined): string {
  if (!cell) return "";
  if (cell.score >= 75) return "bg-emerald-500/10";
  if (cell.score >= 40) return "bg-amber-500/10";
  return "bg-red-500/10";
}

type ExportResult =
  | { saved?: string | null; cancelled?: boolean; error?: string }
  | null
  | undefined;

async function exportCsv(
  rows: readonly AgentEvalMatrixRow[],
  targets: readonly AgentEvalMatrixTarget[]
): Promise<{ kind: "ok" | "error"; text: string } | null> {
  const csv = matrixCsvAll(rows, targets);
  const content = "\ufeff" + csv;
  const filename = "eval-matrix.csv";
  const bridgeSave = window.pywebview?.api?.save_text_file;
  if (window.pywebview) {
    if (!bridgeSave) {
      return { kind: "error", text: "CSV 导出失败：桌面导出接口未就绪" };
    }
    let result: ExportResult;
    try {
      result = await bridgeSave(content, filename);
    } catch (error) {
      return {
        kind: "error",
        text: `CSV 导出失败：${
          error instanceof Error ? error.message : String(error)
        }`,
      };
    }
    if (result?.saved) {
      return { kind: "ok", text: `已导出：${result.saved}` };
    }
    if (result?.cancelled) return null;
    return { kind: "error", text: `CSV 导出失败：${result?.error ?? "未知错误"}` };
  }
  try {
    const blob = new Blob([content], { type: "text/csv;charset=utf-8" });
    const url = URL.createObjectURL(blob);
    const link = document.createElement("a");
    link.href = url;
    link.download = filename;
    document.body.append(link);
    link.click();
    link.remove();
    URL.revokeObjectURL(url);
    return { kind: "ok", text: `已导出：${filename}` };
  } catch (error) {
    return {
      kind: "error",
      text: `CSV 导出失败：${
        error instanceof Error ? error.message : String(error)
      }`,
    };
  }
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
  onInspectFailures,
  emptyTitle = "矩阵还没有结果",
  emptyHint = "选择至少一个已导入任务的 Benchmark 和一个可用模型，运行后会在这里生成二维分数表。",
}: {
  rows: AgentEvalMatrixRow[];
  targets: AgentEvalMatrixTarget[];
  selectedBenchmarkId?: string;
  onSelectBenchmark?: (benchmarkId: string) => void;
  onInspectFailures?: (
    row: AgentEvalMatrixRow,
    target: AgentEvalMatrixTarget
  ) => void;
  emptyTitle?: string;
  emptyHint?: string;
}) {
  const [exportStatus, setExportStatus] = useState<{
    kind: "ok" | "error";
    text: string;
  } | null>(null);
  const bestByRow = matrixBestByRow(rows, targets, "score");
  const handleExport = async () => {
    setExportStatus(null);
    const result = await exportCsv(rows, targets);
    if (result) setExportStatus(result);
  };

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
            onClick={() => void handleExport()}
            className="rounded-lg border border-border px-2 py-1 hover:bg-sidebar"
          >
            导出 CSV
          </button>
        </div>
      </div>
      {exportStatus && (
        <p
          role="status"
          className={`mt-1 text-right text-[11px] ${
            exportStatus.kind === "error" ? "text-red-600" : "text-text-secondary"
          }`}
        >
          {exportStatus.text}
        </p>
      )}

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
                        {onInspectFailures &&
                          cell.source !== "official" &&
                          (matrixFailureCount(cell) ?? 0) > 0 && (
                            <button
                              type="button"
                              onClick={() =>
                                onInspectFailures(row, target)
                              }
                              className="mt-0.5 text-[10px] text-text-secondary underline underline-offset-2 hover:text-text"
                            >
                              查看失败样本
                            </button>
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
      <p className="mt-2 text-[11px] leading-relaxed text-text-secondary">
        每格统一展示：分数（粗体为该行最高分）· 样本覆盖（已评/总题数，官方成绩为样本数）·
        平均耗时 · Token · 失败数。每个 Benchmark 按各自官方计算逻辑折算为 0–100
        分数；本地分数与公开榜的差异通常来自抽样条数、few-shot/提示词、判分实现、模型版本与温度。
      </p>
    </div>
  );
}
