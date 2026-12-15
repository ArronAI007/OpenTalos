import { describe, expect, test } from "vitest";

import type {
  AgentEvalMatrixRow,
  AgentEvalMatrixTarget,
} from "@/lib/agenteval-api";
import {
  formatMatrixMetric,
  matrixBestByRow,
  matrixCsv,
  matrixFailureCount,
  matrixMetricNumber,
} from "@/lib/eval-matrix";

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
    id: "math,suite",
    name: 'Math "Suite"',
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
        timeouts: 1,
        errors: 1,
        incorrect: 1,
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

describe("eval matrix metrics", () => {
  test("computes key metrics and handles missing cells", () => {
    const cell = rows[0].cells["llm:a:"];
    expect(matrixMetricNumber(cell, "score")).toBe(82.5);
    expect(matrixMetricNumber(cell, "latency")).toBe(1300);
    expect(matrixMetricNumber(cell, "tokens")).toBe(1500);
    expect(matrixMetricNumber(cell, "failures")).toBe(3);
    expect(matrixMetricNumber(cell, "samples")).toBe(20);
    expect(matrixMetricNumber(undefined, "score")).toBeNull();
    expect(formatMatrixMetric(undefined, "score")).toBe("—");
    expect(formatMatrixMetric(cell, "latency")).toBe("1.3s");
    expect(formatMatrixMetric(cell, "tokens")).toBe("1.5k");
  });

  test("sums failure modes when failed count is not provided", () => {
    expect(matrixFailureCount(rows[0].cells["llm:b:"])).toBe(5);
  });

  test("finds the row best using each metric's direction", () => {
    expect(matrixBestByRow(rows, targets, "score").get(rows[0].id)).toBe(82.5);
    expect(matrixBestByRow(rows, targets, "latency").get(rows[0].id)).toBe(750);
    expect(matrixBestByRow(rows, targets, "failures").get(rows[0].id)).toBe(3);
  });

  test("exports the visible matrix as escaped CSV", () => {
    const csv = matrixCsv(rows, targets, "score");
    expect(csv).toBe(
      'Benchmark,Metric,Category,Model A,Model B\r\n' +
        '"Math ""Suite""",Acc,math,82.5,64.0'
    );
  });
});
