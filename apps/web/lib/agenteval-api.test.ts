import { afterEach, describe, expect, test, vi } from "vitest";

import {
  deleteAgentEvalOfficialScore,
  importAgentEvalOfficialScores,
  importBenchmarkFile,
  importRemoteBenchmark,
} from "@/lib/agenteval-api";

const originalFetch = globalThis.fetch;

afterEach(() => {
  globalThis.fetch = originalFetch;
  vi.restoreAllMocks();
});

describe("importBenchmarkFile", () => {
  test("posts the file body to the benchmark import-file endpoint", async () => {
    const fetchMock = vi.fn().mockResolvedValue({
      ok: true,
      json: async () => ({
        benchmark_id: "mmlu",
        task_count: 3,
        mode: "file",
        note: "ok",
      }),
    });
    globalThis.fetch = fetchMock as unknown as typeof fetch;

    const file = new Blob(['{"question":"q"}'], { type: "application/json" });
    const result = await importBenchmarkFile("mmlu", file);

    expect(result.task_count).toBe(3);
    expect(fetchMock).toHaveBeenCalledTimes(1);
    const [url, init] = fetchMock.mock.calls[0];
    expect(String(url)).toMatch(/\/benchmarks\/mmlu\/import-file$/);
    expect(init.method).toBe("POST");
    expect(init.body).toBe(file);
  });

  test("surfaces the server detail on failure", async () => {
    const fetchMock = vi.fn().mockResolvedValue({
      ok: false,
      status: 422,
      statusText: "Unprocessable Entity",
      json: async () => ({ detail: "MMLU 导入失败: 没有从文件里解析出任何任务" }),
    });
    globalThis.fetch = fetchMock as unknown as typeof fetch;

    await expect(
      importBenchmarkFile("mmlu", new Blob(["nope"]))
    ).rejects.toThrow("没有从文件里解析出任何任务");
  });
});

describe("official scores", () => {
  test("posts per-target official results to the benchmark endpoint", async () => {
    const fetchMock = vi.fn().mockResolvedValue({
      ok: true,
      json: async () => ({
        id: "1",
        benchmark_id: "swe-sweep",
        target_id: "deepseek-v4.1",
        target_label: "DeepSeek V4.1",
        agent: null,
        harness: "harbor",
        source: null,
        score: 30.91,
        metric: "Bug resolved",
        method: "micro_average",
        samples: 55,
        details: {},
        created_at: "",
        updated_at: "",
      }),
    });
    globalThis.fetch = fetchMock as unknown as typeof fetch;

    const record = await importAgentEvalOfficialScores("swe-sweep", {
      target_id: "deepseek-v4.1",
      tasks: [{ task_id: "swe-sweep-agda", bugs_total: 45, bugs_resolved: 9 }],
    });

    expect(record.score).toBe(30.91);
    const [url, init] = fetchMock.mock.calls[0];
    expect(String(url)).toMatch(/\/benchmarks\/swe-sweep\/official-scores$/);
    expect(init.method).toBe("POST");
    expect(JSON.parse(init.body).tasks).toHaveLength(1);
  });

  test("deletes an official score by target id", async () => {
    const fetchMock = vi.fn().mockResolvedValue({
      ok: true,
      json: async () => ({ deleted: 1 }),
    });
    globalThis.fetch = fetchMock as unknown as typeof fetch;

    expect(await deleteAgentEvalOfficialScore("swe-sweep", "deepseek-v4.1")).toBe(1);
    expect(String(fetchMock.mock.calls[0][0])).toMatch(
      /\/benchmarks\/swe-sweep\/official-scores\/deepseek-v4\.1$/
    );
  });
});

describe("remote dataset import", () => {
  test("posts source + dataset to the import-remote endpoint", async () => {
    const fetchMock = vi.fn().mockResolvedValue({
      ok: true,
      json: async () => ({
        benchmark_id: "ai-modelscope-gsm8k-test",
        name: "MS GSM8K",
        task_count: 1319,
        source: "modelscope",
        dataset: "AI-ModelScope/gsm8k",
        resolved: { platform: "modelscope", split: "test" },
        source_url: "https://modelscope.cn/datasets/AI-ModelScope/gsm8k",
      }),
    });
    globalThis.fetch = fetchMock as unknown as typeof fetch;

    const created = await importRemoteBenchmark({
      source: "modelscope",
      dataset: "AI-ModelScope/gsm8k",
      name: "MS GSM8K",
      split: "test",
    });

    expect(created.task_count).toBe(1319);
    const [url, init] = fetchMock.mock.calls[0];
    expect(String(url)).toMatch(/\/benchmarks\/import-remote$/);
    expect(init.method).toBe("POST");
    const body = JSON.parse(init.body);
    expect(body.source).toBe("modelscope");
    expect(body.dataset).toBe("AI-ModelScope/gsm8k");
    expect(body.split).toBe("test");
  });
});
