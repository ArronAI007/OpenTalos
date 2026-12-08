import type { AppSettings } from "./settings-api";

/** Lets the first paint honour `startup_animation` before the API answers. */
export const SETTINGS_CACHE_KEY = "opentalos.settings.v1";

export function readCachedSettings(): Partial<AppSettings> | null {
  if (typeof window === "undefined") return null;
  try {
    const raw = window.localStorage.getItem(SETTINGS_CACHE_KEY);
    if (!raw) return null;
    const parsed: unknown = JSON.parse(raw);
    return parsed && typeof parsed === "object" ? (parsed as Partial<AppSettings>) : null;
  } catch {
    return null;
  }
}

export function writeCachedSettings(settings: Partial<AppSettings>): void {
  if (typeof window === "undefined") return;
  try {
    window.localStorage.setItem(SETTINGS_CACHE_KEY, JSON.stringify(settings));
  } catch {
    // A full or disabled localStorage must not break saving.
  }
}
