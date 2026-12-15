// @vitest-environment jsdom

import { render, screen } from "@testing-library/react";
import { describe, expect, test } from "vitest";

import type {
  AgentEvalMatrixRow,
  AgentEvalMatrixTarget,
} from "@/lib/agenteval-api";
import { ScoreMatrix } from "./score-matrix";

const targets: AgentEvalMatrixTarget[] = [
  {
    key: "llm:a:",
    label: "Model A",
    detail: "provider-a",
    kind: "llm",
    target_id: "a",
  },
  {
    key: "llm:b:",
    label: "Model B",
    detail: "provider-b",
    kind: "llm",
    target_id: "b",
  },
];

const rows: AgentEvalMatrixRow[] = [
  {
    id: "math",
    name: "Math",
    category: "math",
    metric: "Acc",
    metric_unit: "%",
    score_rule: "mean",
    target_kinds: ["llm"],
    installed: true,
    task_count: 100,
    cells: {
      "llm:a:": {
        score: 82.5,
        samples: 20,
        source: "runs",
        passed: 17,
        failed: 3,
        avg_latency_ms: 1300,
        total_tokens: 1500,
      },
      "llm:b:": {
        score: 64,
        samples: 20,
        source: "official",
        passed: null,
        failed: null,
        avg_latency_ms: 750,
        total_tokens: 900,
        timeouts: 1,
        errors: 0,
        incorrect: 4,
      },
    },
  },
];

describe("ScoreMatrix", () => {
  test("unifies score and key metrics in one table without a metric switcher", async () => {
    render(<ScoreMatrix rows={rows} targets={targets} />);

    expect(screen.getByTestId("score-matrix")).toBeInTheDocument();
    expect(screen.getByText("Math")).toBeInTheDocument();
    expect(screen.getByText("Model A")).toBeInTheDocument();
    expect(screen.getByText("Model B")).toBeInTheDocument();
    expect(screen.getByText("82.5")).toBeInTheDocument();
    expect(screen.getByText("64.0")).toBeInTheDocument();
    expect(screen.getByText(/样本 20\/100/)).toBeInTheDocument();
    expect(screen.getByText(/耗时 1\.3s/)).toBeInTheDocument();
    expect(screen.getByText(/Token 1\.5k/)).toBeInTheDocument();
    expect(screen.getByText(/失败 3/)).toBeInTheDocument();
    // Official cells carry their own sample count and badge.
    expect(screen.getByText(/样本 20 · 耗时 750ms/)).toBeInTheDocument();
    expect(screen.getAllByText(/官方成绩/).length).toBeGreaterThanOrEqual(1);
    // One unified table: no metric tabs to switch between.
    expect(screen.queryByRole("group", { name: "矩阵指标" })).toBeNull();
    expect(screen.queryByRole("button", { name: "平均耗时" })).toBeNull();
    expect(screen.getByRole("button", { name: "导出 CSV" })).toBeInTheDocument();
  });

  test("explains the empty state before both axes have results", () => {
    render(<ScoreMatrix rows={[]} targets={[]} />);
    expect(screen.getByTestId("score-matrix-empty")).toHaveTextContent(
      "矩阵还没有结果"
    );
  });
});
