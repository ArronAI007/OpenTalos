import { beforeEach, describe, expect, test, vi } from "vitest";

const mocks = vi.hoisted(() => ({
  listBenchmarks: vi.fn(),
  listTargets: vi.fn(),
  getMatrix: vi.fn(),
  getLeaderboard: vi.fn(),
}));

vi.mock("@/lib/agenteval-api", async (importOriginal) => {
  const actual = await importOriginal<typeof import("@/lib/agenteval-api")>();
  return {
    ...actual,
    listAgentEvalBenchmarks: mocks.listBenchmarks,
    listAgentEvalTargets: mocks.listTargets,
    getAgentEvalScoreMatrix: mocks.getMatrix,
    getAgentEvalLeaderboard: mocks.getLeaderboard,
  };
});

import {
  cachedEvalBenchmarks,
  cachedEvalLeaderboard,
  cachedEvalMatrix,
  cachedEvalTargets,
  invalidateEvalCache,
  peekEvalBenchmarks,
  peekEvalLeaderboard,
  peekEvalMatrix,
} from "@/lib/eval-cache";

beforeEach(() => {
  invalidateEvalCache();
  mocks.listBenchmarks.mockReset();
  mocks.listTargets.mockReset();
  mocks.getMatrix.mockReset();
  mocks.getLeaderboard.mockReset();
});

describe("eval cache", () => {
  test("reuses benchmarks/targets/matrix within the TTL and exposes peek values", async () => {
    const benchmarks = [{ id: "mmlu", name: "MMLU" }];
    const targets = [{ kind: "llm", target_id: "app-model", available: true }];
    const matrix = { scope: "llm", targets: [], benchmarks: [] };
    mocks.listBenchmarks.mockResolvedValue(benchmarks);
    mocks.listTargets.mockResolvedValue(targets);
    mocks.getMatrix.mockResolvedValue(matrix);

    expect(peekEvalBenchmarks()).toBeNull();
    expect(await cachedEvalBenchmarks()).toEqual(benchmarks);
    expect(await cachedEvalBenchmarks()).toEqual(benchmarks);
    expect(await cachedEvalTargets()).toEqual(targets);
    await cachedEvalTargets();
    await cachedEvalMatrix("llm");
    await cachedEvalMatrix("llm");

    expect(mocks.listBenchmarks).toHaveBeenCalledTimes(1);
    expect(mocks.listTargets).toHaveBeenCalledTimes(1);
    expect(mocks.getMatrix).toHaveBeenCalledTimes(1);
    expect(peekEvalBenchmarks()).toEqual(benchmarks);
    expect(peekEvalMatrix("llm")).toEqual(matrix);
  });

  test("force refresh bypasses the cache and invalidation clears slots", async () => {
    mocks.listBenchmarks.mockResolvedValueOnce([{ id: "a" }]);
    mocks.listBenchmarks.mockResolvedValueOnce([{ id: "b" }]);
    await cachedEvalBenchmarks();
    expect(await cachedEvalBenchmarks(true)).toEqual([{ id: "b" }]);
    expect(mocks.listBenchmarks).toHaveBeenCalledTimes(2);

    invalidateEvalCache();
    expect(peekEvalBenchmarks()).toBeNull();
    // After invalidation the next call fetches again.
    mocks.listBenchmarks.mockResolvedValueOnce([{ id: "c" }]);
    expect(await cachedEvalBenchmarks()).toEqual([{ id: "c" }]);
  });

  test("caches per-benchmark leaderboards and clears them on invalidation", async () => {
    mocks.getLeaderboard.mockResolvedValue([{ rank: 1 }]);
    await cachedEvalLeaderboard("mmlu");
    await cachedEvalLeaderboard("mmlu");
    expect(mocks.getLeaderboard).toHaveBeenCalledTimes(1);
    expect(peekEvalLeaderboard("mmlu")).toEqual([{ rank: 1 }]);

    invalidateEvalCache({ leaderboards: true });
    expect(peekEvalLeaderboard("mmlu")).toBeNull();
    mocks.getLeaderboard.mockResolvedValue([{ rank: 2 }]);
    expect(await cachedEvalLeaderboard("mmlu")).toEqual([{ rank: 2 }]);
  });
});
