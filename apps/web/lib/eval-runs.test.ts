import { describe, expect, test } from "vitest";
import {
  batchSettled,
  isActiveRun,
  mergeActiveRuns,
  sortByRecentRun,
  sortByTimeDesc,
} from "@/lib/eval-runs";
import type { AgentEvalRunSummary } from "@/lib/agenteval-api";

function run(
  id: string,
  status: AgentEvalRunSummary["status"]
): AgentEvalRunSummary {
  return {
    id,
    task_id: `task-${id}`,
    task_name: `task-${id}`,
    target: { kind: "external", target_id: "pi" },
    benchmark_id: "gaia",
    status,
    created_at: "2026-12-12T01:00:00",
    started_at: null,
    ended_at: null,
    error: null,
    report_path: null,
    result: null,
  };
}

describe("isActiveRun", () => {
  test("treats queued and running runs as active", () => {
    expect(isActiveRun(run("a", "queued"))).toBe(true);
    expect(isActiveRun(run("b", "running"))).toBe(true);
  });

  test("treats settled runs as inactive", () => {
    expect(isActiveRun(run("c", "completed"))).toBe(false);
    expect(isActiveRun(run("d", "failed"))).toBe(false);
  });
});

describe("mergeActiveRuns", () => {
  test("re-discovers in-flight runs after the page was unmounted", () => {
    // 切走再切回来：局部状态是空的，服务端还在跑。
    const merged = mergeActiveRuns(
      [],
      [run("a", "running"), run("b", "completed")]
    );

    expect(merged.map((item) => item.id)).toEqual(["a"]);
  });

  test("refreshes tracked runs and keeps their order", () => {
    const current = [run("a", "running"), run("b", "queued")];
    const merged = mergeActiveRuns(current, [
      run("a", "completed"),
      run("b", "running"),
    ]);

    expect(merged.map((item) => `${item.id}:${item.status}`)).toEqual([
      "a:completed",
      "b:running",
    ]);
  });

  test("keeps finished entries so the progress bar keeps its totals", () => {
    const current = [run("a", "completed"), run("b", "running")];
    const merged = mergeActiveRuns(current, [
      run("b", "running"),
      run("c", "running"),
    ]);

    expect(merged.map((item) => item.id)).toEqual(["a", "b", "c"]);
    expect(merged.filter(isActiveRun)).toHaveLength(2);
  });

  test("returns an equal list when nothing changed", () => {
    const current = [run("a", "completed")];
    const merged = mergeActiveRuns(current, [run("a", "completed")]);

    expect(merged).not.toBe(current);
    expect(merged).toEqual(current);
  });
});

describe("batchSettled", () => {
  test("fires once a batch stops having in-flight runs", () => {
    expect(batchSettled(new Set(["a", "b"]), [])).toBe(true);
  });

  test("does not fire while work is still running", () => {
    expect(batchSettled(new Set(["a"]), [run("a", "running")])).toBe(false);
  });

  test("does not fire on a page that never saw an active run", () => {
    expect(batchSettled(new Set(), [])).toBe(false);
  });
});

describe("sortByRecentRun", () => {
  const leaderboardRow = (label: string, lastRunAt: string | null) => ({
    label,
    last_run_at: lastRunAt,
  });

  test("puts the most recently evaluated agent first", () => {
    const rows = [
      leaderboardRow("opentalos", "2026-12-11T14:49:27"),
      leaderboardRow("pi", "2026-12-12T01:03:30"),
      leaderboardRow("codex", "2026-12-11T15:21:15"),
    ];

    expect(sortByRecentRun(rows).map((row) => row.label)).toEqual([
      "pi",
      "codex",
      "opentalos",
    ]);
  });

  test("keeps rows without a timestamp at the bottom", () => {
    const rows = [
      leaderboardRow("never", null),
      leaderboardRow("old", "2026-12-01T00:00:00"),
      leaderboardRow("recent", "2026-12-12T00:00:00"),
    ];

    expect(sortByRecentRun(rows).map((row) => row.label)).toEqual([
      "recent",
      "old",
      "never",
    ]);
  });

  test("does not mutate the input list", () => {
    const rows = [
      leaderboardRow("a", "2026-12-01T00:00:00"),
      leaderboardRow("b", "2026-12-02T00:00:00"),
    ];

    sortByRecentRun(rows);

    expect(rows.map((row) => row.label)).toEqual(["a", "b"]);
  });
});

describe("sortByTimeDesc", () => {
  test("sorts individual runs by their own timestamp field", () => {
    const runs = [
      { id: "a", at: "2026-12-11T10:00:00" },
      { id: "b", at: "2026-12-12T09:30:00" },
      { id: "c", at: "2026-12-11T18:00:00" },
    ];

    expect(sortByTimeDesc(runs, (run) => run.at).map((run) => run.id)).toEqual([
      "b",
      "c",
      "a",
    ]);
  });
});
