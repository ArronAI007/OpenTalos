import type { AppSettings } from "./settings-api";

/** Pure presentation gates used by the quick panel and the loading state. */
export function shouldShowPanelExtra(
  settings: Partial<Pick<AppSettings, "panel_extra">> | null | undefined
): boolean {
  return settings?.panel_extra ?? true;
}

export function shouldShowStartupAnimation(
  settings: Partial<Pick<AppSettings, "startup_animation">> | null | undefined
): boolean {
  return settings?.startup_animation ?? true;
}

export function parseTrayWindows(value: string): string[] {
  const allowed = ["usage", "cost", "status"];
  const windows = value
    .split(",")
    .map((part) => part.trim())
    .filter((part) => allowed.includes(part));
  return windows.length > 0 ? windows : ["usage"];
}

export function toggleTrayWindow(value: string, window: string): string {
  const current = parseTrayWindows(value);
  const next = current.includes(window)
    ? current.filter((entry) => entry !== window)
    : [...current, window];
  return (next.length > 0 ? next : ["usage"]).join(",");
}
