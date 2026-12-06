import { API_URL } from "./api";

export type ThemeSetting = "system" | "light" | "dark";
export type TextSizeSetting = "small" | "normal" | "large";

export interface AppSettings {
  theme: ThemeSetting;
  accent: string;
  text_size: TextSizeSetting;
  reduce_motion: boolean;
  colorblind: boolean;
  provider_in_model_names: boolean;
  day_start: number;
  number_units: "compact" | "chinese";
  allowance_display: "used" | "left";
  tray_show_usage: boolean;
  tray_show_cost: boolean;
  quota_refresh_mode: "auto" | "manual";
  quota_refresh_minutes: number;
  proxy: string;
  plugin_proxy: string;
  update_proxy: string;
  update_source: "auto" | "site" | "github";
  auto_check_updates: boolean;
  auto_backup: boolean;
  contrast: "system" | "more" | "normal";
  wallpaper: string;
  ui_font: string;
  code_font: string;
  language: "zh" | "en";
  loading_bird: boolean;
  tray_click: "panel" | "window";
  quick_panel_shortcut: string;
  panel_artifacts: boolean;
  bar_icon: boolean;
  open_at_login: boolean;
  gateway_paused: boolean;
  quit_ask: boolean;
  restore_agents_on_quit: boolean;
  dock: boolean;
  lightweight: boolean;
  keep_awake: boolean;
  wsl_agents: boolean;
  session_terminal: string;
  gpu_rendering: boolean;
  model_ids_as_names: boolean;
  provider_before_model: boolean;
  tray_windows: string;
  tray_refresh_minutes: number;
  tray_logos: boolean;
  tray_bird: boolean;
  tray_claude_logo: boolean;
  tray_pace: boolean;
  tray_number: boolean;
  total_currency: string;
  card_details: string;
  in_uncached: boolean;
  timezone: string;
  github_token: string;
  named_proxies: string;
  bare_model_ids: boolean;
  image_model: string;
  search_model: string;
  disabled_models: string;
  reply_style: string;
  sync_provider: string;
  show_projects: boolean;
  show_provider_search: boolean;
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
