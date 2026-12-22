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

export interface SyncVersionInfo {
  version: string | null;
  sha256?: string | null;
  created_at?: string | null;
}

/** Newest upload run when it ended in a conflict (automatic backup skip). */
export function latestAutoConflictRun(runs: SyncRun[]): SyncRun | null {
  const latestUpload = runs.find((run) => run.direction === "upload");
  return latestUpload?.status === "conflict" ? latestUpload : null;
}

/** 409 from upload/download: the user must choose which side wins. */
export class SyncConflictError extends Error {
  constructor(
    message: string,
    readonly local: SyncVersionInfo | null,
    readonly remote: SyncVersionInfo | null
  ) {
    super(message);
    this.name = "SyncConflictError";
  }
}

async function call<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await fetch(`${API_URL}${path}`, init);
  if (!response.ok) {
    let detail: unknown = `请求失败（${response.status}）`;
    try {
      const payload = (await response.json()) as { detail?: unknown };
      detail = payload.detail ?? detail;
    } catch {
      // keep the status message
    }
    if (
      response.status === 409 &&
      detail &&
      typeof detail === "object" &&
      ("local" in detail || "remote" in detail)
    ) {
      const conflict = detail as { message?: string; local?: SyncVersionInfo; remote?: SyncVersionInfo };
      throw new SyncConflictError(
        conflict.message ?? "远端备份与本地不同",
        conflict.local ?? null,
        conflict.remote ?? null
      );
    }
    throw new Error(typeof detail === "string" ? detail : JSON.stringify(detail));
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
