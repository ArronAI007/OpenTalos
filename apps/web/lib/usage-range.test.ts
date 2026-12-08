import { describe, expect, test } from "vitest";

import {
  localDateKey,
  tokenPercentiles,
  usageRange,
  visibleInputTokens,
} from "@/lib/usage-range";

describe("tokenPercentiles", () => {
  test("ignores sessions without usage", () => {
    const { median, p90 } = tokenPercentiles([100, null, undefined, 300, 0]);
    expect(median).toBe(300);
    expect(p90).toBe(300);
  });

  test("returns zero when nothing was measured", () => {
    expect(tokenPercentiles([null, 0])).toEqual({ median: 0, p90: 0 });
  });
});

describe("usageRange (day_start)", () => {
  test("today starts at local midnight when day_start is 0", () => {
    expect(usageRange("today", 0, new Date(2026, 11, 7, 0, 5))).toEqual({
      start: "2026-12-07T00:00:00",
    });
  });

  test("before the configured day_start the range still points at yesterday", () => {
    expect(usageRange("today", 6, new Date(2026, 11, 7, 3, 0))).toEqual({
      start: "2026-12-06T06:00:00",
    });
  });

  test("after the configured day_start the range starts today", () => {
    expect(usageRange("today", 6, new Date(2026, 11, 7, 7, 0))).toEqual({
      start: "2026-12-07T06:00:00",
    });
  });

  test("7d covers 7 calendar days from the day_start boundary", () => {
    expect(usageRange("7d", 6, new Date(2026, 11, 7, 7, 0))).toEqual({
      start: "2026-12-01T06:00:00",
    });
  });

  test("30d and 90d subtract calendar days, not 24h blocks", () => {
    expect(usageRange("30d", 0, new Date(2026, 11, 7, 12, 0)).start).toBe(
      "2026-11-08T00:00:00"
    );
    expect(usageRange("90d", 0, new Date(2026, 11, 7, 12, 0)).start).toBe(
      "2026-09-09T00:00:00"
    );
  });

  test("24h stays a rolling window", () => {
    expect(usageRange("24h", 6, new Date(2026, 11, 7, 7, 0))).toEqual({
      start: "2026-12-06T07:00:00",
    });
  });

  test("all has no bounds", () => {
    expect(usageRange("all", 6, new Date(2026, 11, 7, 7, 0))).toEqual({});
  });
});

describe("localDateKey", () => {
  test("stays on the local day at both edges", () => {
    expect(localDateKey(new Date(2026, 11, 7, 0, 30))).toBe("2026-12-07");
    expect(localDateKey(new Date(2026, 11, 7, 23, 30))).toBe("2026-12-07");
  });
});

describe("visibleInputTokens", () => {
  test("subtracts cache only when uncached is selected", () => {
    expect(visibleInputTokens(100, 40, false)).toBe(100);
    expect(visibleInputTokens(100, 40, true)).toBe(60);
    expect(visibleInputTokens(10, 40, true)).toBe(0);
  });
});
