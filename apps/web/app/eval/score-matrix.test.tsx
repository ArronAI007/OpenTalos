// @vitest-environment jsdom

import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, test, vi } from "vitest";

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

  test("lets failed local cells open their failed samples", async () => {
    const onInspect = vi.fn();
    render(
      <ScoreMatrix
        rows={rows}
        targets={targets}
        onInspectFailures={onInspect}
      />
    );
    // Model B is an official score cell, so only Model A offers the link.
    const buttons = screen.getAllByRole("button", { name: "查看失败样本" });
    expect(buttons).toHaveLength(1);
    await userEvent.click(buttons[0]);
    expect(onInspect).toHaveBeenCalledTimes(1);
    expect(onInspect.mock.calls[0][0].id).toBe("math");
    expect(onInspect.mock.calls[0][1].key).toBe("llm:a:");
  });

  test("explains the empty state before both axes have results", () => {
    render(<ScoreMatrix rows={[]} targets={[]} />);
    expect(screen.getByTestId("score-matrix-empty")).toHaveTextContent(
      "矩阵还没有结果"
    );
  });
});

describe("ScoreMatrix CSV export", () => {
  afterEach(() => {
    delete (window as unknown as { pywebview?: unknown }).pywebview;
  });

  test("uses the desktop bridge when running inside the webview", async () => {
    const save = vi.fn().mockResolvedValue({ saved: "/tmp/eval-matrix.csv" });
    (window as unknown as { pywebview?: unknown }).pywebview = {
      api: { save_text_file: save },
    };
    const user = userEvent.setup();
    render(<ScoreMatrix rows={rows} targets={targets} />);

    await user.click(screen.getByRole("button", { name: "导出 CSV" }));

    expect(save).toHaveBeenCalledTimes(1);
    const [content, filename] = save.mock.calls[0];
    expect(filename).toBe("eval-matrix.csv");
    expect(content).toContain(
      "Benchmark,指标,分类,模型,模型说明,来源,分数,样本数,总任务数,样本覆盖,平均耗时(ms),Token,失败数,超时数,错误数,答错数"
    );
    expect(content).toContain(
      'Math,Acc,math,Model A,provider-a,本次运行,82.5,20,100,20/100,1300,1500,3,,,'
    );
    expect(await screen.findByRole("status")).toHaveTextContent(
      "已导出：/tmp/eval-matrix.csv"
    );
  });

  test("reports export errors instead of failing silently", async () => {
    (window as unknown as { pywebview?: unknown }).pywebview = {
      api: {
        save_text_file: vi.fn().mockResolvedValue({ saved: null, error: "disk full" }),
      },
    };
    const user = userEvent.setup();
    render(<ScoreMatrix rows={rows} targets={targets} />);

    await user.click(screen.getByRole("button", { name: "导出 CSV" }));

    expect(await screen.findByRole("status")).toHaveTextContent(
      "CSV 导出失败：disk full"
    );
  });
});
