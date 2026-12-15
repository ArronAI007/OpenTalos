// @vitest-environment jsdom

import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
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
  test("renders the selected benchmark x model matrix and switches key metrics", async () => {
    const user = userEvent.setup();
    render(<ScoreMatrix rows={rows} targets={targets} />);

    expect(screen.getByTestId("score-matrix")).toBeInTheDocument();
    expect(screen.getByText("Math")).toBeInTheDocument();
    expect(screen.getByText("Model A")).toBeInTheDocument();
    expect(screen.getByText("Model B")).toBeInTheDocument();
    expect(screen.getByText("82.5")).toBeInTheDocument();
    expect(screen.getByText(/通过 17 · 失败 3 · 1.3s · 1.5k tok/)).toBeInTheDocument();

    const latency = screen.getByRole("button", { name: "平均耗时" });
    await user.click(latency);

    expect(latency).toHaveAttribute("aria-pressed", "true");
    expect(screen.getByText("1.3s")).toBeInTheDocument();
    expect(screen.getByText("750ms")).toBeInTheDocument();
  });

  test("explains the empty state before both axes have results", () => {
    render(<ScoreMatrix rows={[]} targets={[]} />);
    expect(screen.getByTestId("score-matrix-empty")).toHaveTextContent(
      "矩阵还没有结果"
    );
  });
});
