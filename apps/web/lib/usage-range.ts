/**
 * Shared usage-time helpers.
 *
 * The ledger stores local timestamps, so every boundary here is local time;
 * never convert to UTC (`toISOString`) for day keys.
 */

export type UsagePeriod = "today" | "24h" | "7d" | "30d" | "90d" | "all";

function stamp(date: Date): string {
  const pad = (value: number) => String(value).padStart(2, "0");
  return (
    `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}` +
    `T${pad(date.getHours())}:${pad(date.getMinutes())}:${pad(date.getSeconds())}`
  );
}

/** Most recent occurrence of the configured "day starts at" hour. */
export function dayStartInstant(dayStartHour: number, now: Date): Date {
  const start = new Date(now);
  start.setHours(dayStartHour, 0, 0, 0);
  if (start.getTime() > now.getTime()) start.setDate(start.getDate() - 1);
  return start;
}

/**
 * Start bound for a usage period. `today`/`7d`/`30d`/`90d` respect the
 * "day starts at" setting; `24h` stays a rolling window.
 */
export function usageRange(
  period: UsagePeriod,
  dayStartHour: number,
  now: Date = new Date()
): { start?: string; end?: string } {
  if (period === "all") return {};
  if (period === "24h") {
    return { start: stamp(new Date(now.getTime() - 24 * 3600_000)) };
  }
  const start = dayStartInstant(dayStartHour, now);
  const days = period === "today" ? 1 : period === "7d" ? 7 : period === "30d" ? 30 : 90;
  if (days > 1) start.setDate(start.getDate() - (days - 1));
  return { start: stamp(start) };
}

/** Local `YYYY-MM-DD` key for the 53-week heatmap (matches ledger buckets). */
export function localDateKey(date: Date): string {
  const pad = (value: number) => String(value).padStart(2, "0");
  return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}`;
}

/** Median/p90 ignore sessions whose log carried no usage at all (FR-006). */
export function tokenPercentiles(values: Array<number | null | undefined>): { median: number; p90: number } {
  const measured = values
    .filter((value): value is number => typeof value === "number" && value > 0)
    .sort((a, b) => a - b);
  if (measured.length === 0) return { median: 0, p90: 0 };
  const median = measured[Math.floor(measured.length / 2)];
  const p90 = measured[Math.min(measured.length - 1, Math.floor(measured.length * 0.9))];
  return { median, p90 };
}

/** Usage table input column: hide cached tokens when the user asks for uncached. */
export function visibleInputTokens(
  input: number,
  cached: number,
  uncachedOnly: boolean
): number {
  return uncachedOnly ? Math.max(0, input - cached) : input;
}
