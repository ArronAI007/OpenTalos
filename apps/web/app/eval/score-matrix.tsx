"use client";

import type {
  AgentEvalMatrixTarget,
  AgentEvalMatrixRow,
} from "@/lib/agenteval-api";

function formatScore(value: number): string {
  return value.toFixed(1);
}

/**
 * Industry-style benchmark × model matrix: rows are benchmarks, columns are
 * models/targets, every cell is the benchmark's own official-metric score
 * (0-100) with the row maximum in bold.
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
  const visibleRows = rows.filter(
    (row) =>
      Object.keys(row.cells).length > 0 || row.id === selectedBenchmarkId
  );
  const visibleTargets = targets.filter((target) =>
    visibleRows.some((row) => target.key in row.cells)
  );
  if (visibleRows.length === 0 || visibleTargets.length === 0) {
    return (
      <p className="mt-3 text-sm text-text-secondary">
        还没有任何分数：运行评估或导入官方成绩后，这里会按 Benchmark × 模型列出分数。
      </p>
    );
  }
  const bestByRow = new Map<string, number>();
  for (const row of visibleRows) {
    const values = Object.values(row.cells).map((cell) => cell.score);
    if (values.length > 0) bestByRow.set(row.id, Math.max(...values));
  }
  return (
    <div className="mt-3 overflow-x-auto">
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
                  if (!cell) {
                    return (
                      <td
                        key={target.key}
                        className="px-2 py-2 text-right tabular-nums text-text-secondary"
                      >
                        —
                      </td>
                    );
                  }
                  return (
                    <td
                      key={target.key}
                      className="px-2 py-2 text-right tabular-nums"
                      title={`${cell.score.toFixed(2)} 分 · ${cell.samples ?? 0} 样本 · ${
                        cell.source === "official" ? "官方成绩" : "本服务评分"
                      }`}
                    >
                      <span
                        className={
                          cell.score === best
                            ? "font-semibold text-text"
                            : "text-text-secondary"
                        }
                      >
                        {formatScore(cell.score)}
                      </span>
                    </td>
                  );
                })}
              </tr>
            );
          })}
        </tbody>
      </table>
      <p className="mt-2 text-[11px] text-text-secondary">
        每个 Benchmark 按各自官方计算逻辑折算为 0–100 分数（Acc / pass@1 / Bug resolved / Success rate），粗体为该行最高分。
      </p>
    </div>
  );
}
