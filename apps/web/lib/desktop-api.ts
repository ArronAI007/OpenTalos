/** Thin wrapper over the pywebview JS bridge; absent in a plain browser. */

export interface DesktopResult {
  ok: boolean;
  status?: string;
  error?: string;
  requires_restart?: boolean;
}

interface DesktopBridge {
  set_shortcut?: (value: string) => Promise<DesktopResult>;
  capabilities?: () => Promise<Record<string, { available: boolean; reason?: string }>>;
}

export function desktopBridge(): DesktopBridge | null {
  if (typeof window === "undefined") return null;
  const api = (window as unknown as { pywebview?: { api?: DesktopBridge } }).pywebview?.api;
  return api ?? null;
}

export async function applyShortcut(value: string): Promise<DesktopResult> {
  const bridge = desktopBridge();
  if (!bridge?.set_shortcut) {
    return { ok: false, status: "unavailable", error: "桌面端未运行，快捷键未注册" };
  }
  return bridge.set_shortcut(value);
}
