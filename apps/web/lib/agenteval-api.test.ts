import { afterEach, describe, expect, test, vi } from "vitest";

import { importBenchmarkFile } from "@/lib/agenteval-api";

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
