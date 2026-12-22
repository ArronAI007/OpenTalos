import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";

import { describe, expect, test } from "vitest";

import { SETTINGS_KEYS, isAppSettings, normalizeSettings } from "@/lib/settings-api";
import { SETTINGS_GROUPS } from "@/lib/settings-groups";

const DEFAULTS = {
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
} as const;

describe("settings contract", () => {
  test("keys cover the defaults and stay unique", () => {
    expect([...SETTINGS_KEYS].sort()).toEqual(Object.keys(DEFAULTS).sort());
    expect(new Set(SETTINGS_KEYS).size).toBe(SETTINGS_KEYS.length);
  });

  test("normalizeSettings keeps known keys and drops unknown ones", () => {
    const normalized = normalizeSettings({ ...DEFAULTS, mystery: 1 });
    expect(normalized.timezone).toBe("");
    expect("mystery" in normalized).toBe(false);
  });

  test("isAppSettings rejects wrong enum values", () => {
    expect(isAppSettings(DEFAULTS)).toBe(true);
    expect(isAppSettings({ ...DEFAULTS, sync_provider: "ftp" })).toBe(false);
    expect(isAppSettings({ ...DEFAULTS, backup_interval_hours: 0 })).toBe(false);
    expect(isAppSettings({ ...DEFAULTS, gateway_max_failover_attempts: 0 })).toBe(false);
    expect(isAppSettings({ ...DEFAULTS, gateway_max_failover_attempts: 11 })).toBe(false);
    expect(isAppSettings({ ...DEFAULTS, desktop_restart_window_seconds: 29 })).toBe(false);
  });

  test("groups cover every key exactly once", () => {
    const grouped = SETTINGS_GROUPS.flatMap((group) => group.keys);
    expect(grouped.sort()).toEqual([...SETTINGS_KEYS].sort());
    expect(new Set(grouped).size).toBe(grouped.length);
  });

  test("no migrated control is labelled after the upstream brand (SC-010)", () => {
    const source = readFileSync(
      fileURLToPath(new URL("../app/settings/page.tsx", import.meta.url)),
      "utf8"
    );
    // Explanatory copy may mention where an OpenTalos setting came from; the
    // excluded brand items are the ones that would become user-facing controls.
    expect(source).not.toMatch(/(?:label|title)="[^"]*magpie/i);
  });
});
