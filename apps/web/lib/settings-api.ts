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
