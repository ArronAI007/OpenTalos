import type { RunSummary } from "./runs-api";

export function statusLabel(status: string): string {
  if (status === "completed") return "✓";
  if (status === "failed") return "✗";
  if (status === "running") return "进行中";
  if (status === "cancelled") return "已取消";
  return status;
}

export function formatDuration(
  run: Pick<RunSummary, "status" | "duration_seconds">
): string {
  if (run.status === "running") return "进行中";
  return `${run.duration_seconds.toFixed(1)}s`;
}

export function formatStartedAt(value: string | null): string {
  if (!value) return "—";
  const match = /^(\d{4})-(\d{2})-(\d{2})T(\d{2}):(\d{2}):(\d{2})/.exec(value);
  if (!match) return value;
  const [, , month, day, hour, minute, second] = match;
  return `${month}-${day} ${hour}:${minute}:${second}`;
}

export function shortRunId(sessionId: string): string {
  return `#${sessionId.slice(-4)}`;
}
