import { API_URL } from "./api";

export interface SyncStatus {
  provider: string;
  configured: boolean;
  last_sync_at: string | null;
  last_direction: string | null;
  last_version: string | null;
  auto_backup: boolean;
  backup_interval_hours: number;
}

export interface SyncRun {
  id: number;
  provider: string;
  direction: string;
  status: string;
  version: string | null;
  bytes: number;
  attempts: number;
  error: string | null;
  started_at: string;
  finished_at: string | null;
}

async function call<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await fetch(`${API_URL}${path}`, init);
  if (!response.ok) {
    let detail = `请求失败（${response.status}）`;
    try {
      const payload = (await response.json()) as { detail?: unknown };
      detail = typeof payload.detail === "string" ? payload.detail : JSON.stringify(payload.detail);
    } catch {
      // keep the status message
    }
    throw new Error(detail);
  }
  return (await response.json()) as T;
}

export const getSyncStatus = () => call<SyncStatus>("/api/sync/status");
export const listSyncRuns = () => call<{ runs: SyncRun[] }>("/api/sync/runs?limit=10");
export const uploadBackup = (force?: "local" | "remote") =>
  call<{ version: string; bytes: number }>("/api/sync/upload", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ force: force ?? null }),
  });
export const downloadBackup = () =>
  call<{ version: string; files: number; restored: string[] }>("/api/sync/download", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ apply: true }),
  });
export const testSyncProvider = () =>
  call<{ ok: boolean; latency_ms: number }>("/api/sync/providers/test", { method: "POST" });
export const saveSecret = (name: string, value: string) =>
  call<{ ok: boolean; set: Record<string, boolean> }>("/api/settings/secrets", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ name, value }),
  });
