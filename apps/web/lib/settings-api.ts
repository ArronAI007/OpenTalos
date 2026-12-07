import { API_URL } from "./api";

/** Target key set (21); mirrors `SETTINGS_SPEC` in app_settings.py. */
export const SETTINGS_KEYS = [
  "accent",
  "allowance_display",
  "code_font",
  "contrast",
  "day_start",
  "disabled_models",
  "language",
  "number_units",
  "proxy",
  "quota_refresh_minutes",
  "quota_refresh_mode",
  "reduce_motion",
  "show_projects",
  "show_provider_search",
  "text_size",
  "theme",
  "tray_refresh_minutes",
  "tray_show_cost",
  "tray_show_usage",
  "ui_font",
  "wallpaper",
] as const;

export type ThemeSetting = "system" | "light" | "dark";
export type TextSizeSetting = "small" | "normal" | "large";

export interface AppSettings {
  theme: ThemeSetting;
  accent: string;
  text_size: TextSizeSetting;
  reduce_motion: boolean;
  contrast: "system" | "more" | "normal";
  wallpaper: string;
  ui_font: string;
  code_font: string;
  language: "zh" | "en";
  show_projects: boolean;
  show_provider_search: boolean;
  allowance_display: "used" | "left";
  tray_show_usage: boolean;
  tray_show_cost: boolean;
  tray_refresh_minutes: number;
  number_units: "compact" | "chinese";
  day_start: number;
  quota_refresh_mode: "auto" | "manual";
  quota_refresh_minutes: number;
  disabled_models: string;
  proxy: string;
}

export type AppSettingsPatch = Partial<AppSettings>;

export interface ProxyTestResult {
  ok: boolean;
  status: number | null;
  latency_ms: number;
  proxy: string;
  error?: string;
}

export async function getAppSettings(): Promise<AppSettings> {
  return fetchJson<{ settings: AppSettings }>(`${API_URL}/api/settings`, {
    cache: "no-store",
  }).then((data) => data.settings);
}

export async function updateAppSettings(
  patch: AppSettingsPatch
): Promise<AppSettings> {
  return fetchJson<{ settings: AppSettings }>(`${API_URL}/api/settings`, {
    method: "PATCH",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ settings: patch }),
  }).then((data) => data.settings);
}

export async function resetAppSettings(): Promise<AppSettings> {
  return fetchJson<{ settings: AppSettings }>(`${API_URL}/api/settings/reset`, {
    method: "POST",
  }).then((data) => data.settings);
}

export async function exportAppSettings(): Promise<{
  schema: string;
  settings: AppSettings;
}> {
  return fetchJson(`${API_URL}/api/settings/export`, { cache: "no-store" });
}

export async function importAppSettings(
  settings: AppSettings
): Promise<AppSettings> {
  return fetchJson<{ settings: AppSettings }>(`${API_URL}/api/settings/import`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ settings }),
  }).then((data) => data.settings);
}

export async function testProxy(
  proxy?: string
): Promise<ProxyTestResult> {
  return fetchJson(`${API_URL}/api/settings/proxy-test`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ proxy: proxy ?? "" }),
  });
}

// fetchJson 定义在 api.ts，但未导出；这里复用同等的错误处理。
async function fetchJson<T>(url: string, init?: RequestInit): Promise<T> {
  const response = await fetch(url, init);
  if (!response.ok) {
    let detail = `请求失败（${response.status}）`;
    try {
      const payload = (await response.json()) as { detail?: string };
      if (payload.detail) detail = payload.detail;
    } catch {
      // ignore non-JSON errors
    }
    throw new Error(detail);
  }
  if (response.status === 204) return undefined as T;
  return (await response.json()) as T;
}
