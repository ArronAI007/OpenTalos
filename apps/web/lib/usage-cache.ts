"use client";

import {
  fetchUsageReport,
  fetchUsageSummary,
  listProviderAccounts,
  listQuotaHistory,
  type ProviderAccount,
  type QuotaSnapshot,
  type UsageReportSeriesRow,
  type UsageSummary,
} from "@/lib/model-control-api";
import { fetchGatewayUsage, type GatewayUsageSummary } from "@/lib/gateway-api";

export interface UsageOverviewCache {
  controlUsage: UsageSummary | null;
  gatewayUsage: GatewayUsageSummary | null;
  accounts: ProviderAccount[];
  quotaHistory: QuotaSnapshot[];
  dailySeries: UsageReportSeriesRow[];
  ready: boolean;
}

let cache: UsageOverviewCache = {
  controlUsage: null,
  gatewayUsage: null,
  accounts: [],
  quotaHistory: [],
  dailySeries: [],
  ready: false,
};
let inFlight: Promise<UsageOverviewCache> | null = null;

export function getUsageOverviewCache(): UsageOverviewCache {
  return cache;
}

function mergeQuota(previous: QuotaSnapshot[], latest: QuotaSnapshot[]): QuotaSnapshot[] {
  const byId = new Map(previous.map((quota) => [quota.id, quota]));
  for (const quota of latest) byId.set(quota.id, quota);
  return [...byId.values()].sort((a, b) => b.read_at.localeCompare(a.read_at));
}

function fetchOverview(): Promise<UsageOverviewCache> {
  if (inFlight) return inFlight;
  // After the initial full history, refreshes only ask for recent snapshots
  // and merge them into the cache instead of re-downloading 500 rows.
  const limit = cache.ready ? 50 : 500;
  const request = Promise.allSettled([
    fetchUsageSummary(),
    fetchGatewayUsage(),
    listProviderAccounts(),
    listQuotaHistory({ limit }),
  ])
    .then(async ([control, gateway, accounts, history]) => {
      const wasReady = cache.ready;
      const quotaHistory =
        history.status === "fulfilled"
          ? wasReady
            ? mergeQuota(cache.quotaHistory, history.value)
            : history.value
          : cache.quotaHistory;
      cache = {
        controlUsage: control.status === "fulfilled" ? control.value : cache.controlUsage,
        gatewayUsage: gateway.status === "fulfilled" ? gateway.value : cache.gatewayUsage,
        accounts: accounts.status === "fulfilled" ? accounts.value : cache.accounts,
        quotaHistory,
        dailySeries: cache.dailySeries,
        ready:
          wasReady ||
          control.status === "fulfilled" ||
          gateway.status === "fulfilled" ||
          history.status === "fulfilled",
      };
      if (quotaHistory.length > 0) {
        const days = quotaHistory.map((quota) => quota.read_at.slice(0, 10)).sort();
        const oldest = days[0];
        const now = new Date();
        const today = `${now.getFullYear()}-${String(now.getMonth() + 1).padStart(2, "0")}-${String(now.getDate()).padStart(2, "0")}`;
        // Initial preload spans all quota days; later refreshes only replace
        // today's attribution rows and keep the rest of the cache.
        const start = wasReady && cache.dailySeries.length > 0 ? today : oldest;
        try {
          const report = await fetchUsageReport({ start: `${start}T00:00:00`, end: `${today}T23:59:59` });
          const kept =
            wasReady && cache.dailySeries.length > 0
              ? cache.dailySeries.filter((row) => !row.bucket.startsWith(today))
              : [];
          const byKey = new Map(kept.map((row) => [`${row.bucket}|${row.provider}|${row.client_name}|${row.model_resolved}`, row]));
          for (const row of report.daily_series) {
            byKey.set(`${row.bucket}|${row.provider}|${row.client_name}|${row.model_resolved}`, row);
          }
          cache = { ...cache, dailySeries: [...byKey.values()] };
        } catch {
          // Attribution is optional; the quota table still renders without it.
        }
      }
      return cache;
    })
    .finally(() => {
      inFlight = null;
    });
  inFlight = request;
  return request;
}

/** Startup prefetch: called once by AppShell so the overview opens instantly. */
export function ensureUsageOverview(): Promise<UsageOverviewCache> {
  if (cache.ready) return Promise.resolve(cache);
  return fetchOverview();
}

/** Refresh checks; quota history is merged incrementally in the cache. */
export function refreshUsageOverview(): Promise<UsageOverviewCache> {
  return fetchOverview();
}
