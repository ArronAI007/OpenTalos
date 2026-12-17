import { describe, expect, test } from "vitest";

import type {
  AgentEvalMatrixRow,
  AgentEvalMatrixTarget,
} from "@/lib/agenteval-api";
import {
  formatMatrixMetric,
  matrixBestByRow,
  matrixCellSummary,
  matrixCsv,
  matrixCsvAll,
  matrixFailureCount,
  matrixMetricNumber,
  matrixRowsWithCells,
  matrixSampleCoverage,
  matrixTargetsBySource,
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

describe("unified cell metrics", () => {
  test("shows sample coverage for run cells and plain samples for official ones", () => {
    expect(matrixSampleCoverage(rows[0].cells["llm:a:"], 100)).toBe("20/100");
    expect(matrixSampleCoverage(rows[0].cells["llm:b:"], 100)).toBe("20");
    expect(
      matrixCellSummary(rows[0].cells["llm:a:"], 100)
    ).toEqual(["样本 20/100", "耗时 1.3s", "Token 1.5k", "失败 3"]);
    expect(
      matrixCellSummary(rows[0].cells["llm:b:"], 100)
    ).toEqual(["样本 20", "耗时 750ms", "Token 900", "失败 5", "官方成绩"]);
  });

  test("exports one tidy row per benchmark and model with explicit columns", () => {
    const csv = matrixCsvAll(rows, targets);
    const [header, ...lines] = csv.split("\r\n");
    expect(header.split(",")).toEqual([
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
    ]);
    expect(lines).toHaveLength(2);
    expect(lines[0]).toBe(
      '"Math ""Suite""",Acc,math,Model A,provider-a,本次运行,82.5,20,100,20/100,1300,1500,3,1,1,1'
    );
    expect(lines[1]).toBe(
      '"Math ""Suite""",Acc,math,Model B,provider-b,官方成绩,64.0,20,100,20,750,900,5,1,0,4'
    );
  });
});


describe("official vs local split", () => {
  test("splits columns by source and keeps rows with cells", () => {
    const withOfficial = [
      ...targets,
      {
        key: "official:brand",
        label: "Brand Model",
        detail: "官方发布成绩",
        kind: "official" as const,
        target_id: "brand",
      },
    ];
    const rowsWithOfficial = [
      ...rows,
      {
        ...rows[0],
        id: "official-only",
        cells: {
          "official:brand": {
            score: 65.7,
            samples: 65,
            source: "official" as const,
            passed: null,
            failed: null,
          },
        },
      },
    ];
    const split = matrixTargetsBySource(withOfficial);
    expect(split.official.map((t) => t.key)).toEqual(["official:brand"]);
    expect(split.local.map((t) => t.key)).toEqual(["llm:a:", "llm:b:"]);
    expect(
      matrixRowsWithCells(rowsWithOfficial, split.official).map((r) => r.id)
    ).toEqual(["official-only"]);
    expect(
      matrixRowsWithCells(rowsWithOfficial, split.local).map((r) => r.id)
    ).toEqual(["math,suite"]);
  });
});
