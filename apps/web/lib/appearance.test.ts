import { describe, expect, test } from "vitest";

// Contracts for `appearance.ts` (data-model.md → 外观本地缓存).
// Activated by T019 (US4): drop `.skip` once the module exists.

const CACHE_KEY = "opentalos.appearance.v1";

describe("appearance cache", () => {
  test.skip("round-trips a valid cache entry", async () => {
    const { readCachedAppearance, rememberAppearance } = await import("@/lib/appearance");
    localStorage.setItem(
      CACHE_KEY,
      JSON.stringify({ v: 1, theme: "dark", language: "en", accent: "#123456", text_size: "large", ui_font: "", code_font: "", wallpaper: "", reduce_motion: true, contrast: "more" })
    );
    expect(readCachedAppearance()?.theme).toBe("dark");
    rememberAppearance({ theme: "light", language: "zh", accent: "", text_size: "normal", ui_font: "", code_font: "", wallpaper: "", reduce_motion: false, contrast: "system" });
    expect(JSON.parse(localStorage.getItem(CACHE_KEY) ?? "{}").theme).toBe("light");
  });

  test.skip("drops caches with an unknown version", async () => {
    const { readCachedAppearance } = await import("@/lib/appearance");
    localStorage.setItem(CACHE_KEY, JSON.stringify({ v: 2, theme: "dark" }));
    expect(readCachedAppearance()).toBeNull();
    expect(localStorage.getItem(CACHE_KEY)).toBeNull();
  });

  test.skip("drops caches with a wrong field type", async () => {
    const { readCachedAppearance } = await import("@/lib/appearance");
    localStorage.setItem(CACHE_KEY, JSON.stringify({ v: 1, theme: "dark", reduce_motion: "yes" }));
    expect(readCachedAppearance()).toBeNull();
  });

  test.skip("toAppearance only carries appearance fields", async () => {
    const { toAppearance } = await import("@/lib/appearance");
    const trimmed = toAppearance({
      theme: "dark", language: "en", accent: "", text_size: "normal", ui_font: "", code_font: "", wallpaper: "", reduce_motion: false, contrast: "system",
      disabled_models: "x", proxy: "http://p", day_start: 6,
    } as never);
    expect(Object.keys(trimmed).sort()).toEqual(
      ["accent", "code_font", "contrast", "language", "reduce_motion", "text_size", "theme", "ui_font", "wallpaper"]
    );
  });
});
