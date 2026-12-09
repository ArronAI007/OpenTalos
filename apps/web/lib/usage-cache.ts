"use client";

import {
  fetchUsageSummary,
  listProviderAccounts,
  listQuotaHistory,
  type ProviderAccount,
  type QuotaSnapshot,
  type UsageSummary,
} from "@/lib/model-control-api";
import { fetchGatewayUsage, type GatewayUsageSummary } from "@/lib/gateway-api";

export interface UsageOverviewCache {
  controlUsage: UsageSummary | null;
  gatewayUsage: GatewayUsageSummary | null;
  accounts: ProviderAccount[];
  quotaHistory: QuotaSnapshot[];
  ready: boolean;
}

let cache: UsageOverviewCache = {
  controlUsage: null,
  gatewayUsage: null,
  accounts: [],
  quotaHistory: [],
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
    .then(([control, gateway, accounts, history]) => {
      cache = {
        controlUsage: control.status === "fulfilled" ? control.value : cache.controlUsage,
        gatewayUsage: gateway.status === "fulfilled" ? gateway.value : cache.gatewayUsage,
        accounts: accounts.status === "fulfilled" ? accounts.value : cache.accounts,
        quotaHistory:
          history.status === "fulfilled"
            ? cache.ready
              ? mergeQuota(cache.quotaHistory, history.value)
              : history.value
            : cache.quotaHistory,
        ready:
          cache.ready ||
          control.status === "fulfilled" ||
          gateway.status === "fulfilled" ||
          history.status === "fulfilled",
      };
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
