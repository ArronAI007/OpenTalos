import { SETTINGS_KEYS, type AppSettings } from "./settings-api";

export interface SettingsGroup {
  id: string;
  label: string;
  keys: (keyof AppSettings)[];
}

/** UI grouping; every key belongs to exactly one group (015 T016). */
export const SETTINGS_GROUPS: SettingsGroup[] = [
  {
    id: "appearance",
    label: "外观与辅助",
    keys: [
      "theme", "accent", "text_size", "reduce_motion", "contrast", "wallpaper",
      "ui_font", "code_font", "colorblind_safe", "language",
    ],
  },
  { id: "sidebar", label: "侧栏", keys: ["show_projects", "show_provider_search"] },
  { id: "allowance", label: "额度显示", keys: ["allowance_display", "number_units", "day_start"] },
  {
    id: "tray",
    label: "菜单栏与快速面板",
    keys: [
      "tray_show_usage", "tray_show_cost", "tray_refresh_minutes", "tray_show_logo",
      "tray_show_pace", "tray_show_number", "tray_click", "tray_windows",
      "startup_animation", "quick_panel_shortcut", "panel_extra",
    ],
  },
  {
    id: "lifecycle",
    label: "启动与生命周期",
    keys: [
      "open_at_login", "quit_ask", "restore_agents_on_quit", "dock_visible",
      "keep_awake", "lightweight_mode", "wsl_agents", "session_terminal",
      "session_terminal_command", "gpu_rendering",
      "desktop_restart_limit", "desktop_restart_window_seconds",
    ],
  },
  {
    id: "models",
    label: "模型显示",
    keys: [
      "provider_in_model_names", "bare_model_ids", "provider_first",
      "model_card_details", "in_uncached", "image_model", "reply_style",
      "timezone", "disabled_models",
    ],
  },
  { id: "network", label: "网络代理", keys: ["proxy", "update_proxy", "named_proxies", "active_named_proxy"] },
  { id: "updates", label: "更新", keys: ["auto_check_updates", "update_source", "update_source_url"] },
  {
    id: "sync",
    label: "同步与备份",
    keys: [
      "auto_backup", "backup_interval_hours", "backup_scopes", "sync_provider",
      "sync_webdav_url", "sync_webdav_user", "sync_s3_endpoint", "sync_s3_region",
      "sync_s3_bucket", "sync_s3_prefix", "sync_github_repo", "sync_github_path",
    ],
  },
  { id: "quota", label: "配额刷新", keys: ["quota_refresh_mode", "quota_refresh_minutes"] },
  {
    id: "gateway",
    label: "网关可靠性",
    keys: [
      "gateway_max_failover_attempts",
      "gateway_candidate_failure_threshold",
      "gateway_candidate_cooldown_seconds",
    ],
  },
];

export function allGroupedKeys(): string[] {
  return SETTINGS_GROUPS.flatMap((group) => group.keys);
}

export function assertGroupsCoverSettings(): void {
  const grouped = allGroupedKeys().sort();
  const keys = [...SETTINGS_KEYS].sort();
  if (grouped.length !== keys.length || grouped.some((key, index) => key !== keys[index])) {
    throw new Error("settings groups must cover every settings key exactly once");
  }
}
