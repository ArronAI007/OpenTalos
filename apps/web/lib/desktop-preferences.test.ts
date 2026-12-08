import { describe, expect, test } from "vitest";

import {
  parseTrayWindows,
  shouldShowPanelExtra,
  shouldShowStartupAnimation,
  toggleTrayWindow,
} from "@/lib/desktop-preferences";

describe("desktop presentation gates", () => {
  test("panel extra defaults to visible", () => {
    expect(shouldShowPanelExtra(null)).toBe(true);
    expect(shouldShowPanelExtra({ panel_extra: false })).toBe(false);
  });

  test("startup animation defaults to visible", () => {
    expect(shouldShowStartupAnimation(undefined)).toBe(true);
    expect(shouldShowStartupAnimation({ startup_animation: false })).toBe(false);
  });

  test("tray windows ignore unknown values and never go empty", () => {
    expect(parseTrayWindows("cost,status")).toEqual(["cost", "status"]);
    expect(parseTrayWindows("bogus")).toEqual(["usage"]);
    expect(toggleTrayWindow("usage", "usage")).toBe("usage");
    expect(toggleTrayWindow("usage", "cost")).toBe("usage,cost");
    expect(toggleTrayWindow("usage,cost", "cost")).toBe("usage");
  });
});
