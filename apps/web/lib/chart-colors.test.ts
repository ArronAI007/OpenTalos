import { describe, expect, test } from "vitest";

import { chartPalette, COLORBLIND_CHART_COLORS, DEFAULT_CHART_COLORS, statusLabel } from "@/lib/chart-colors";

describe("chart colors", () => {
  test("switches palettes for colorblind modes", () => {
    expect(chartPalette(null)).toEqual(DEFAULT_CHART_COLORS);
    expect(chartPalette("none")).toEqual(DEFAULT_CHART_COLORS);
    expect(chartPalette("deutan")).toEqual(COLORBLIND_CHART_COLORS);
  });

  test("maps known request statuses and keeps unknown ones", () => {
    expect(statusLabel("ok")).toBe("成功");
    expect(statusLabel("failed")).toBe("失败");
    expect(statusLabel("custom")).toBe("custom");
  });
});
