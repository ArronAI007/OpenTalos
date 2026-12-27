/**
 * Appearance settings: DOM application + a validated local cache.
 *
 * The cache lets the first paint use the saved look before the settings API
 * answers; the server value wins once it arrives (011 US4).
 */

export interface AppearanceSettings {
  theme: "system" | "light" | "dark";
  language: "zh" | "en";
  accent: string;
  text_size: "small" | "normal" | "large";
  ui_font: string;
  code_font: string;
  wallpaper: string;
  reduce_motion: boolean;
  contrast: "system" | "more" | "normal";
  colorblind_safe?: "none" | "deutan" | "protan" | "tritan";
  lightweight_mode?: boolean;
}

export const APPEARANCE_CACHE_KEY = "opentalos.appearance.v1";

const THEMES = ["system", "light", "dark"] as const;
const SIZES = ["small", "normal", "large"] as const;
const CONTRASTS = ["system", "more", "normal"] as const;
const COLORBLIND = ["none", "deutan", "protan", "tritan"] as const;

function isString(value: unknown): value is string {
  return typeof value === "string";
}

function isAppearance(value: unknown): value is AppearanceSettings {
  if (!value || typeof value !== "object") return false;
  const item = value as Record<string, unknown>;
  return (
    THEMES.includes(item.theme as (typeof THEMES)[number]) &&
    (item.language === "zh" || item.language === "en") &&
    isString(item.accent) &&
    SIZES.includes(item.text_size as (typeof SIZES)[number]) &&
    isString(item.ui_font) &&
    isString(item.code_font) &&
    isString(item.wallpaper) &&
    typeof item.reduce_motion === "boolean" &&
    CONTRASTS.includes(item.contrast as (typeof CONTRASTS)[number]) &&
    (item.colorblind_safe === undefined ||
      COLORBLIND.includes(item.colorblind_safe as (typeof COLORBLIND)[number])) &&
    (item.lightweight_mode === undefined || typeof item.lightweight_mode === "boolean")
  );
}

export function readCachedAppearance(): AppearanceSettings | null {
  try {
    const raw = localStorage.getItem(APPEARANCE_CACHE_KEY);
    if (!raw) return null;
    const parsed = JSON.parse(raw) as { v?: unknown } & Record<string, unknown>;
    if (parsed?.v !== 1 || !isAppearance(parsed)) {
      localStorage.removeItem(APPEARANCE_CACHE_KEY);
      return null;
    }
    return parsed as unknown as AppearanceSettings;
  } catch {
    return null;
  }
}

export function applyAppearance(settings: AppearanceSettings): void {
  if (typeof document === "undefined") return;
  const root = document.documentElement;
  const dark =
    settings.theme === "dark" ||
    (settings.theme === "system" &&
      window.matchMedia("(prefers-color-scheme: dark)").matches);
  root.classList.toggle("dark", dark);
  root.classList.toggle(
    "reduce-motion",
    settings.reduce_motion || settings.lightweight_mode === true
  );
  root.dataset.textSize = settings.text_size;
  root.lang = settings.language === "en" ? "en" : "zh-CN";
  root.classList.toggle("contrast-more", settings.contrast === "more");
  const colorblind = settings.colorblind_safe ?? "none";
  if (colorblind === "none") delete root.dataset.colorblind;
  else root.dataset.colorblind = colorblind;

  if (settings.ui_font) root.style.setProperty("--ui-font", settings.ui_font);
  else root.style.removeProperty("--ui-font");
  if (settings.code_font) root.style.setProperty("--code-font", settings.code_font);
  else root.style.removeProperty("--code-font");

  const wallpaper = settings.wallpaper.trim();
  if (wallpaper) {
    root.style.setProperty("--wallpaper-image", `url("${wallpaper.replaceAll('"', "")}")`);
    root.dataset.wallpaper = "1";
  } else {
    root.style.removeProperty("--wallpaper-image");
    delete root.dataset.wallpaper;
  }

  if (settings.accent) root.style.setProperty("--color-accent", settings.accent);
  else root.style.removeProperty("--color-accent");

  try {
    localStorage.setItem("opentalos.theme", dark ? "dark" : "light");
    localStorage.setItem("opentalos.language", settings.language);
  } catch {
    // Private windows can reject writes; appearance still applies.
  }
}

export function rememberAppearance(settings: AppearanceSettings): void {
  try {
    const prefersDark =
      typeof window !== "undefined" &&
      typeof window.matchMedia === "function" &&
      window.matchMedia("(prefers-color-scheme: dark)").matches;
    const effectiveDark =
      settings.theme === "dark" ||
      (settings.theme === "system" && prefersDark);
    localStorage.setItem(APPEARANCE_CACHE_KEY, JSON.stringify({ v: 1, ...settings }));
    localStorage.setItem("opentalos.theme", effectiveDark ? "dark" : "light");
    localStorage.setItem("opentalos.language", settings.language);
    window.dispatchEvent(new CustomEvent("opentalos-settings-changed"));
  } catch {
    // Ignore: the cache is an optimisation, not a requirement.
  }
}

/**
 * Startup order: paint with the cached look, then reconcile with the server.
 * A failing settings call never blocks or throws (FR-015).
 */
export function hydrateAppearance(
  loadSettings: () => Promise<AppearanceSettings>
): void {
  const cached = readCachedAppearance();
  if (cached) applyAppearance(cached);
  loadSettings()
    .then((settings) => {
      const appearance = toAppearance(settings);
      applyAppearance(appearance);
      rememberAppearance(appearance);
    })
    .catch(() => undefined);
}

/**
 * Sidebar toggles live in their own localStorage keys (the sidebar reads them
 * directly), so the settings page must keep them in sync too.
 */
export function rememberSidebarPrefs(
  showProjects: boolean,
  showProviderSearch: boolean
): void {
  try {
    localStorage.setItem("opentalos.showProjects", showProjects ? "1" : "0");
    localStorage.setItem("opentalos.showProviderSearch", showProviderSearch ? "1" : "0");
  } catch {
    // Ignore: private windows can reject writes.
  }
}

/** Whitelist so prices/tokens/settings never end up in browser storage. */
export function toAppearance(settings: AppearanceSettings): AppearanceSettings {
  return {
    theme: settings.theme,
    language: settings.language,
    accent: settings.accent,
    text_size: settings.text_size,
    ui_font: settings.ui_font,
    code_font: settings.code_font,
    wallpaper: settings.wallpaper,
    reduce_motion: settings.reduce_motion,
    contrast: settings.contrast,
    colorblind_safe: settings.colorblind_safe ?? "none",
    lightweight_mode: settings.lightweight_mode === true,
  };
}
