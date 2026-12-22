/** Thin wrapper over the pywebview JS bridge; absent in a plain browser. */

export interface DesktopResult {
  ok: boolean;
  status?: string;
  error?: string;
  requires_restart?: boolean;
}

interface DesktopBridge {
  set_shortcut?: (value: string) => Promise<DesktopResult>;
  apply_desktop_setting?: (key: string, value: unknown) => Promise<DesktopResult>;
  capabilities?: () => Promise<Record<string, { available: boolean; reason?: string }>>;
  notify?: (title: string, body: string) => Promise<DesktopResult>;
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

export async function applyDesktopSetting(
  key: string,
  value: unknown
): Promise<DesktopResult> {
  const bridge = desktopBridge();
  if (!bridge?.apply_desktop_setting) {
    return { ok: true }; // settings still persist; the desktop applies them next launch
  }
  return bridge.apply_desktop_setting(key, value);
}

export async function openTerminal(path: string): Promise<DesktopResult> {
  const response = await fetch(`${process.env.NEXT_PUBLIC_API_URL ?? "http://127.0.0.1:8400"}/api/desktop/open-terminal`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ path }),
  });
  if (!response.ok) {
    let detail = `打开终端失败（${response.status}）`;
    try {
      const payload = (await response.json()) as { detail?: string };
      if (payload.detail) detail = payload.detail;
    } catch {
      // ignore non-JSON errors
    }
    return { ok: false, error: detail };
  }
  return { ok: true };
}

export async function notifyDesktop(title: string, body: string): Promise<DesktopResult> {
  const bridge = desktopBridge();
  if (bridge?.notify) {
    try {
      return await bridge.notify(title, body);
    } catch {
      return { ok: false, error: "桌面通知失败" };
    }
  }
  try {
    const response = await fetch(
      `${process.env.NEXT_PUBLIC_API_URL ?? "http://127.0.0.1:8400"}/api/desktop/notify`,
      {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ title, body }),
      }
    );
    if (!response.ok) return { ok: false, error: `通知失败（${response.status}）` };
    return (await response.json()) as DesktopResult;
  } catch {
    return { ok: false, error: "通知服务不可用" };
  }
}

export async function getDesktopCapabilities(): Promise<
  Record<string, { available: boolean; reason?: string }>
> {
  const response = await fetch(
    `${process.env.NEXT_PUBLIC_API_URL ?? "http://127.0.0.1:8400"}/api/desktop/capabilities`,
    { cache: "no-store" }
  );
  if (!response.ok) return {};
  const payload = (await response.json()) as {
    capabilities?: Record<string, { available: boolean; reason?: string }>;
  };
  return payload.capabilities ?? {};
}
