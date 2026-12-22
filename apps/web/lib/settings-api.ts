import { API_URL } from "./api";
import { writeCachedSettings } from "./settings-cache";

/** Target key set; mirrors `SETTINGS_SPEC` in app_settings.py (015 FR-002). */
export const SETTINGS_KEYS = [
  "accent",
  "active_named_proxy",
  "allowance_display",
  "auto_backup",
  "auto_check_updates",
  "backup_interval_hours",
  "backup_scopes",
  "bare_model_ids",
  "code_font",
  "colorblind_safe",
  "contrast",
  "day_start",
  "disabled_models",
  "desktop_restart_limit",
  "desktop_restart_window_seconds",
  "dock_visible",
  "gateway_candidate_cooldown_seconds",
  "gateway_candidate_failure_threshold",
  "gateway_max_failover_attempts",
  "gpu_rendering",
  "image_model",
  "in_uncached",
  "keep_awake",
  "language",
  "lightweight_mode",
  "model_card_details",
  "named_proxies",
  "number_units",
  "open_at_login",
  "panel_extra",
  "provider_first",
  "provider_in_model_names",
  "proxy",
  "quit_ask",
  "quick_panel_shortcut",
  "quota_refresh_minutes",
  "quota_refresh_mode",
  "reduce_motion",
  "reply_style",
  "restore_agents_on_quit",
  "session_terminal",
  "session_terminal_command",
  "show_projects",
  "show_provider_search",
  "startup_animation",
  "sync_github_path",
  "sync_github_repo",
  "sync_provider",
  "sync_s3_bucket",
  "sync_s3_endpoint",
  "sync_s3_prefix",
  "sync_s3_region",
  "sync_webdav_url",
  "sync_webdav_user",
  "text_size",
  "theme",
  "timezone",
  "tray_click",
  "tray_refresh_minutes",
  "tray_show_cost",
  "tray_show_logo",
  "tray_show_number",
  "tray_show_pace",
  "tray_show_usage",
  "tray_windows",
  "ui_font",
  "update_proxy",
  "update_source",
  "update_source_url",
  "wallpaper",
  "wsl_agents",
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
  colorblind_safe: "none" | "deutan" | "protan" | "tritan";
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
  tray_show_logo: boolean;
  tray_show_pace: boolean;
  tray_show_number: boolean;
  tray_click: "panel" | "window";
  tray_windows: string;
  startup_animation: boolean;
  quick_panel_shortcut: string;
  panel_extra: boolean;
  open_at_login: boolean;
  quit_ask: boolean;
  restore_agents_on_quit: boolean;
  dock_visible: boolean;
  keep_awake: boolean;
  lightweight_mode: boolean;
  wsl_agents: boolean;
  session_terminal: "system" | "terminal" | "iterm" | "wt" | "gnome" | "custom";
  session_terminal_command: string;
  gpu_rendering: boolean;
  provider_in_model_names: boolean;
  bare_model_ids: boolean;
  provider_first: boolean;
  model_card_details: "compact" | "full";
  in_uncached: boolean;
  image_model: string;
  reply_style: "concise" | "balanced" | "detailed";
  timezone: string;
  disabled_models: string;
  proxy: string;
  update_proxy: string;
  named_proxies: string;
  active_named_proxy: string;
  auto_check_updates: boolean;
  update_source: "auto" | "github" | "mirror";
  update_source_url: string;
  auto_backup: boolean;
  backup_interval_hours: number;
  backup_scopes: string;
  sync_provider: "none" | "webdav" | "s3" | "github";
  sync_webdav_url: string;
  sync_webdav_user: string;
  sync_s3_endpoint: string;
  sync_s3_region: string;
  sync_s3_bucket: string;
  sync_s3_prefix: string;
  sync_github_repo: string;
  sync_github_path: string;
  gateway_max_failover_attempts: number;
  gateway_candidate_failure_threshold: number;
  gateway_candidate_cooldown_seconds: number;
  desktop_restart_limit: number;
  desktop_restart_window_seconds: number;
}

/** Mirrors `DEFAULT_SETTINGS` in app_settings.py; used before the API answers. */
export const SETTINGS_DEFAULTS: AppSettings = {
  theme: "system",
  accent: "",
  text_size: "normal",
  reduce_motion: false,
  contrast: "system",
  wallpaper: "",
  ui_font: "",
  code_font: "",
  colorblind_safe: "none",
  language: "zh",
  show_projects: true,
  show_provider_search: true,
  allowance_display: "used",
  tray_show_usage: true,
  tray_show_cost: true,
  tray_refresh_minutes: 30,
  number_units: "compact",
  day_start: 0,
  quota_refresh_mode: "manual",
  quota_refresh_minutes: 30,
  tray_show_logo: true,
  tray_show_pace: true,
  tray_show_number: true,
  tray_click: "panel",
  tray_windows: "usage",
  startup_animation: true,
  quick_panel_shortcut: "",
  panel_extra: true,
  open_at_login: false,
  quit_ask: true,
  restore_agents_on_quit: false,
  dock_visible: true,
  keep_awake: false,
  lightweight_mode: false,
  wsl_agents: false,
  session_terminal: "system",
  session_terminal_command: "",
  gpu_rendering: true,
  provider_in_model_names: true,
  bare_model_ids: false,
  provider_first: false,
  model_card_details: "full",
  in_uncached: false,
  image_model: "",
  reply_style: "balanced",
  timezone: "",
  disabled_models: "",
  proxy: "",
  update_proxy: "",
  named_proxies: "[]",
  active_named_proxy: "",
  auto_check_updates: true,
  update_source: "auto",
  update_source_url: "",
  auto_backup: false,
  backup_interval_hours: 24,
  backup_scopes: "settings,providers,agents",
  sync_provider: "none",
  sync_webdav_url: "",
  sync_webdav_user: "",
  sync_s3_endpoint: "",
  sync_s3_region: "us-east-1",
  sync_s3_bucket: "",
  sync_s3_prefix: "opentalos/",
  sync_github_repo: "",
  sync_github_path: "backups/",
  gateway_max_failover_attempts: 3,
  gateway_candidate_failure_threshold: 3,
  gateway_candidate_cooldown_seconds: 60,
  desktop_restart_limit: 3,
  desktop_restart_window_seconds: 300,
};

export type AppSettingsPatch = Partial<AppSettings>;

const ENUMS: { [K in keyof AppSettings]?: readonly unknown[] } = {
  theme: ["system", "light", "dark"],
  text_size: ["small", "normal", "large"],
  contrast: ["system", "more", "normal"],
  colorblind_safe: ["none", "deutan", "protan", "tritan"],
  language: ["zh", "en"],
  allowance_display: ["used", "left"],
  number_units: ["compact", "chinese"],
  quota_refresh_mode: ["auto", "manual"],
  tray_click: ["panel", "window"],
  session_terminal: ["system", "terminal", "iterm", "wt", "gnome", "custom"],
  model_card_details: ["compact", "full"],
  reply_style: ["concise", "balanced", "detailed"],
  update_source: ["auto", "github", "mirror"],
  sync_provider: ["none", "webdav", "s3", "github"],
};

const INT_RANGES: { [K in keyof AppSettings]?: readonly [number, number] } = {
  tray_refresh_minutes: [1, 1440],
  quota_refresh_minutes: [1, 1440],
  day_start: [0, 6],
  backup_interval_hours: [1, 720],
  gateway_max_failover_attempts: [1, 10],
  gateway_candidate_failure_threshold: [1, 20],
  gateway_candidate_cooldown_seconds: [1, 3600],
  desktop_restart_limit: [1, 10],
  desktop_restart_window_seconds: [30, 3600],
};

/** Keep known keys with the right primitive type and drop everything else. */
export function normalizeSettings(input: unknown): Partial<AppSettings> {
  if (!input || typeof input !== "object") return {};
  const source = input as Record<string, unknown>;
  const result: Record<string, unknown> = {};
  for (const key of SETTINGS_KEYS) {
    if (key in source) result[key] = source[key];
  }
  return result as Partial<AppSettings>;
}

export function isAppSettings(input: unknown): input is AppSettings {
  if (!input || typeof input !== "object") return false;
  const source = input as Record<string, unknown>;
  if (Object.keys(source).some((key) => !SETTINGS_KEYS.includes(key as never))) {
    return false;
  }
  for (const key of SETTINGS_KEYS) {
    if (!(key in source)) return false;
    const value = source[key];
    const choices = ENUMS[key];
    if (choices) {
      if (typeof value !== "string" || !choices.includes(value)) return false;
      continue;
    }
    const range = INT_RANGES[key];
    if (range) {
      if (typeof value !== "number" || value < range[0] || value > range[1]) return false;
      continue;
    }
    if (typeof value !== "string" && typeof value !== "boolean") return false;
  }
  return true;
}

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
  }).then((data) => {
    writeCachedSettings(data.settings);
    return data.settings;
  });
}

export async function updateAppSettings(
  patch: AppSettingsPatch
): Promise<AppSettings> {
  return fetchJson<{ settings: AppSettings }>(`${API_URL}/api/settings`, {
    method: "PATCH",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ settings: patch }),
  }).then((data) => {
    writeCachedSettings(data.settings);
    return data.settings;
  });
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
  proxy?: string,
  kind: "global" | "update" = "global"
): Promise<ProxyTestResult> {
  return fetchJson(`${API_URL}/api/settings/proxy-test`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ proxy: proxy ?? "", kind }),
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
