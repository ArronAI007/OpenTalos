/**
 * Short-lived cache for the evaluation catalog data shared by the 大模型评估 and
 * Agent 评估 tabs. Switching tabs remounts the page; without a cache every
 * switch refetched benchmarks, targets, leaderboard and the score matrix.
 * Mutations (imports, runs, deletes) invalidate the affected slots explicitly.
 */
import {
  getAgentEvalLeaderboard,
  getAgentEvalScoreMatrix,
  listAgentEvalBenchmarks,
  listAgentEvalTargets,
  type AgentEvalBenchmark,
  type AgentEvalLeaderboardEntry,
  type AgentEvalScoreMatrix,
  type AgentEvalTargetPreset,
} from "./agenteval-api";

const TTL_MS = 20_000;
const MAX_LEADERBOARDS = 12;

interface Slot<T> {
  at: number;
  data: T;
}

let benchmarksSlot: Slot<AgentEvalBenchmark[]> | null = null;
let targetsSlot: Slot<AgentEvalTargetPreset[]> | null = null;
const matrixSlots: Partial<Record<"llm" | "agent", Slot<AgentEvalScoreMatrix>>> = {};
const leaderboardSlots = new Map<string, Slot<AgentEvalLeaderboardEntry[]>>();
const inflight = new Map<string, Promise<unknown>>();

function isFresh<T>(slot: Slot<T> | null | undefined): slot is Slot<T> {
  return Boolean(slot) && Date.now() - (slot as Slot<T>).at < TTL_MS;
}

function peek<T>(slot: Slot<T> | null | undefined): T | null {
  return isFresh(slot) ? (slot as Slot<T>).data : null;
}

function load<T>(
  key: string,
  fetcher: () => Promise<T>,
  store: (slot: Slot<T>) => void,
  current: Slot<T> | null | undefined,
  force: boolean
): Promise<T> {
  if (!force && isFresh(current)) return Promise.resolve(current.data);
  const running = inflight.get(key);
  if (running) return running as Promise<T>;
  const promise = fetcher()
    .then((data) => {
      store({ at: Date.now(), data });
      return data;
    })
    .finally(() => inflight.delete(key));
  inflight.set(key, promise);
  return promise;
}

export function peekEvalBenchmarks(): AgentEvalBenchmark[] | null {
  return peek(benchmarksSlot);
}

export function peekEvalTargets(): AgentEvalTargetPreset[] | null {
  return peek(targetsSlot);
}

export function peekEvalMatrix(
  scope: "llm" | "agent"
): AgentEvalScoreMatrix | null {
  return peek(matrixSlots[scope]);
}

export function peekEvalLeaderboard(
  benchmarkId: string
): AgentEvalLeaderboardEntry[] | null {
  return peek(leaderboardSlots.get(benchmarkId));
}

export function cachedEvalBenchmarks(
  force = false
): Promise<AgentEvalBenchmark[]> {
  return load(
    "benchmarks",
    listAgentEvalBenchmarks,
    (slot) => {
      benchmarksSlot = slot;
    },
    benchmarksSlot,
    force
  );
}

export function cachedEvalTargets(
  force = false
): Promise<AgentEvalTargetPreset[]> {
  return load(
    "targets",
    listAgentEvalTargets,
    (slot) => {
      targetsSlot = slot;
    },
    targetsSlot,
    force
  );
}

export function cachedEvalMatrix(
  scope: "llm" | "agent",
  force = false
): Promise<AgentEvalScoreMatrix> {
  return load(
    `matrix:${scope}`,
    () => getAgentEvalScoreMatrix(scope),
    (slot) => {
      matrixSlots[scope] = slot;
    },
    matrixSlots[scope],
    force
  );
}

export function cachedEvalLeaderboard(
  benchmarkId: string,
  force = false
): Promise<AgentEvalLeaderboardEntry[]> {
  return load(
    `leaderboard:${benchmarkId}`,
    () => getAgentEvalLeaderboard(benchmarkId),
    (slot) => {
      leaderboardSlots.set(benchmarkId, slot);
      while (leaderboardSlots.size > MAX_LEADERBOARDS) {
        const oldest = leaderboardSlots.keys().next().value;
        if (oldest === undefined) break;
        leaderboardSlots.delete(oldest);
      }
    },
    leaderboardSlots.get(benchmarkId),
    force
  );
}

export function invalidateEvalCache(options?: {
  benchmarks?: boolean;
  leaderboards?: boolean;
  matrix?: boolean;
}): void {
  const all = options === undefined;
  if (all || options?.benchmarks) {
    benchmarksSlot = null;
    targetsSlot = null;
    inflight.delete("benchmarks");
    inflight.delete("targets");
  }
  if (all || options?.matrix) {
    delete matrixSlots.llm;
    delete matrixSlots.agent;
    inflight.delete("matrix:llm");
    inflight.delete("matrix:agent");
  }
  if (all || options?.leaderboards) {
    leaderboardSlots.clear();
    for (const key of Array.from(inflight.keys())) {
      if (key.startsWith("leaderboard:")) inflight.delete(key);
    }
  }
}
