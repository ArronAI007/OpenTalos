// @vitest-environment jsdom

import { describe, expect, test } from "vitest";

// Contracts for `appearance.ts` (data-model.md → 外观本地缓存).
// Activated by T019 (US4): drop `.skip` once the module exists.

const CACHE_KEY = "opentalos.appearance.v1";

describe("appearance cache", () => {
  test("round-trips a valid cache entry", async () => {
    const { readCachedAppearance, rememberAppearance } = await import("@/lib/appearance");
    localStorage.setItem(
      CACHE_KEY,
      JSON.stringify({ v: 1, theme: "dark", language: "en", accent: "#123456", text_size: "large", ui_font: "", code_font: "", wallpaper: "", reduce_motion: true, contrast: "more" })
    );
    expect(readCachedAppearance()?.theme).toBe("dark");
    rememberAppearance({ theme: "light", language: "zh", accent: "", text_size: "normal", ui_font: "", code_font: "", wallpaper: "", reduce_motion: false, contrast: "system" });
    expect(JSON.parse(localStorage.getItem(CACHE_KEY) ?? "{}").theme).toBe("light");
  });

  test("drops caches with an unknown version", async () => {
    const { readCachedAppearance } = await import("@/lib/appearance");
    localStorage.setItem(CACHE_KEY, JSON.stringify({ v: 2, theme: "dark" }));
    expect(readCachedAppearance()).toBeNull();
    expect(localStorage.getItem(CACHE_KEY)).toBeNull();
  });

  test("drops caches with a wrong field type", async () => {
    const { readCachedAppearance } = await import("@/lib/appearance");
    localStorage.setItem(CACHE_KEY, JSON.stringify({ v: 1, theme: "dark", reduce_motion: "yes" }));
    expect(readCachedAppearance()).toBeNull();
  });

  test("toAppearance only carries appearance fields", async () => {
    const { toAppearance } = await import("@/lib/appearance");
    const trimmed = toAppearance({
      theme: "dark", language: "en", accent: "", text_size: "normal", ui_font: "", code_font: "", wallpaper: "", reduce_motion: false, contrast: "system",
      disabled_models: "x", proxy: "http://p", day_start: 6,
    } as never);
    expect(Object.keys(trimmed).sort()).toEqual(
      ["accent", "code_font", "colorblind_safe", "contrast", "language", "lightweight_mode", "reduce_motion", "text_size", "theme", "ui_font", "wallpaper"]
    );
  });
});

describe("hydrateAppearance", () => {
  test("paints with the cache before the server answers", async () => {
    const { hydrateAppearance } = await import("@/lib/appearance");
    localStorage.setItem(
      CACHE_KEY,
      JSON.stringify({ v: 1, theme: "dark", language: "zh", accent: "#ff0000", text_size: "large", ui_font: "", code_font: "", wallpaper: "", reduce_motion: false, contrast: "system" })
    );

    hydrateAppearance(() => new Promise(() => undefined));

    expect(document.documentElement.classList.contains("dark")).toBe(true);
    expect(document.documentElement.dataset.textSize).toBe("large");
    expect(document.documentElement.style.getPropertyValue("--color-accent")).toBe("#ff0000");
  });

  test("server settings win and are cached", async () => {
    const { hydrateAppearance } = await import("@/lib/appearance");
    hydrateAppearance(async () => ({
      theme: "light", language: "en", accent: "", text_size: "small", ui_font: "", code_font: "", wallpaper: "", reduce_motion: true, contrast: "more",
    }));
    await Promise.resolve();
    await Promise.resolve();

    expect(document.documentElement.dataset.textSize).toBe("small");
    expect(localStorage.getItem("opentalos.language")).toBe("en");
    expect(JSON.parse(localStorage.getItem(CACHE_KEY) ?? "{}").text_size).toBe("small");
  });

  test("a failing settings call keeps the cached look", async () => {
    const { hydrateAppearance } = await import("@/lib/appearance");
    localStorage.setItem(
      CACHE_KEY,
      JSON.stringify({ v: 1, theme: "dark", language: "en", accent: "", text_size: "normal", ui_font: "", code_font: "", wallpaper: "", reduce_motion: false, contrast: "system" })
    );

    hydrateAppearance(async () => { throw new Error("offline"); });
    await Promise.resolve();

    expect(document.documentElement.classList.contains("dark")).toBe(true);
    expect(localStorage.getItem("opentalos.language")).toBe("en");
  });
});

describe("cache shape", () => {
  test("stores only appearance fields plus the version", async () => {
    const { rememberAppearance } = await import("@/lib/appearance");
    rememberAppearance({
      theme: "dark", language: "en", accent: "#123456", text_size: "normal", ui_font: "", code_font: "", wallpaper: "", reduce_motion: false, contrast: "system",
    });

    const stored = JSON.parse(localStorage.getItem(CACHE_KEY) ?? "{}");
    expect(Object.keys(stored).sort()).toEqual(
      ["accent", "code_font", "contrast", "language", "reduce_motion", "text_size", "theme", "ui_font", "v", "wallpaper"]
    );
    expect(localStorage.getItem("opentalos.theme")).toBe("dark");
    expect(localStorage.getItem("opentalos.language")).toBe("en");
  });

  test("stores the effective light theme when theme is system on a light OS", async () => {
    const { rememberAppearance } = await import("@/lib/appearance");
    rememberAppearance({
      theme: "system", language: "zh", accent: "", text_size: "normal", ui_font: "", code_font: "", wallpaper: "", reduce_motion: false, contrast: "system",
    });
    expect(localStorage.getItem("opentalos.theme")).toBe("light");
  });
});

  test("accepts the 'normal' contrast option used by the settings page", async () => {
    const { readCachedAppearance } = await import("@/lib/appearance");
    localStorage.setItem(
      CACHE_KEY,
      JSON.stringify({ v: 1, theme: "light", language: "zh", accent: "", text_size: "normal", ui_font: "", code_font: "", wallpaper: "", reduce_motion: false, contrast: "normal" })
    );
    expect(readCachedAppearance()?.contrast).toBe("normal");
  });

describe("rememberSidebarPrefs", () => {
  test("keeps the sidebar localStorage keys in sync", async () => {
    const { rememberSidebarPrefs } = await import("@/lib/appearance");
    rememberSidebarPrefs(false, true);
    expect(localStorage.getItem("opentalos.showProjects")).toBe("0");
    expect(localStorage.getItem("opentalos.showProviderSearch")).toBe("1");
  });
});

describe("lightweight mode", () => {
  test("implies reduced motion and is cached", async () => {
    const { applyAppearance, toAppearance } = await import("@/lib/appearance");
    applyAppearance(
      toAppearance({
        theme: "light", language: "zh", accent: "", text_size: "normal",
        ui_font: "", code_font: "", wallpaper: "", reduce_motion: false,
        contrast: "system", colorblind_safe: "none", lightweight_mode: true,
      })
    );
    expect(document.documentElement.classList.contains("reduce-motion")).toBe(true);
    expect(toAppearance({
      theme: "light", language: "zh", accent: "", text_size: "normal",
      ui_font: "", code_font: "", wallpaper: "", reduce_motion: false,
      contrast: "system", lightweight_mode: true,
    }).lightweight_mode).toBe(true);
  });
});
