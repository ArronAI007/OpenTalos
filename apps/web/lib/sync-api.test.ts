import { describe, expect, test } from "vitest";

import { latestAutoConflictRun, type SyncRun } from "@/lib/sync-api";

function run(overrides: Partial<SyncRun>): SyncRun {
  return {
    id: 1,
    provider: "webdav",
    direction: "upload",
    status: "ok",
    version: "20261207T000000Z",
    bytes: 10,
    attempts: 1,
    error: null,
    started_at: "2026-12-07T00:00:00+00:00",
    finished_at: "2026-12-07T00:00:01+00:00",
    ...overrides,
  };
}

describe("automatic sync conflicts", () => {
  test("picks newest upload run only when it is a conflict", () => {
    const runs = [
      run({ id: 3, status: "ok" }),
      run({ id: 2, status: "conflict", error: "remote backup differs" }),
      run({ id: 1, status: "conflict" }),
    ];
    expect(latestAutoConflictRun(runs)).toBeNull();
    expect(latestAutoConflictRun(runs.slice(1))?.id).toBe(2);
  });

  test("ignores download runs and clean history", () => {
    expect(latestAutoConflictRun([run({ id: 4, direction: "download", status: "conflict" })])).toBeNull();
    expect(latestAutoConflictRun([run({ id: 5 })])).toBeNull();
    expect(latestAutoConflictRun([])).toBeNull();
  });
});
