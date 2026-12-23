"use client";

import Link from "next/link";
import { Fragment, useEffect, useRef, useState } from "react";

import {
  listQuotaHistory,
  listUsageRequests,
  fetchUsageReport,
  refreshProviderQuotas,
  downloadUsageCsv,
  type ProviderAccount,
  type QuotaSnapshot,
  type UsageReport,
  type UsageReportSeriesRow,
  type UsageRequestPage,
  type UsageSummary,
} from "@/lib/model-control-api";
import type { GatewayUsageSummary } from "@/lib/gateway-api";
import {
  getAppSettings,
  type AppSettings,
} from "@/lib/settings-api";
import { localDateKey, usageRange, visibleInputTokens } from "@/lib/usage-range";
import {
  ensureUsageOverview,
  getUsageOverviewCache,
  refreshUsageOverview,
  type UsageOverviewCache,
} from "@/lib/usage-cache";
import { chartPalette, statusLabel } from "@/lib/chart-colors";
import { REQUEST_COLUMNS } from "@/lib/usage-columns";
import { allowanceValue } from "@/lib/allowance";
import {
  canonicalModelName,
  displayProvider,
  normalizeAgentName,
} from "@/lib/usage-attribution";
import { ContextPanel } from "@/components/usage/ContextPanel";
import { SessionsPanel } from "@/components/usage/SessionsPanel";
import {
  ManagementPageHeader,
} from "@/components/ui/ManagementPage";

function periodRange(
  period: "today" | "24h" | "7d" | "30d" | "all" | "custom",
  customStart: string,
  customEnd: string,
  dayStart = 0,
): { start?: string; end?: string } {
  if (period === "custom") {
    return {
      start: customStart ? `${customStart}T00:00:00` : undefined,
      end: customEnd ? `${customEnd}T23:59:59` : undefined,
    };
  }
  return usageRange(period, dayStart);
}

const REQUEST_SORT_KEYS = new Set([
  "created_at", "cost_usd", "duration_ms", "input_tokens",
  "output_tokens", "model", "provider",
]);

export default function UsagePage() {
  const [controlUsage, setControlUsage] = useState<UsageSummary | null>(null);
  const [gatewayUsage, setGatewayUsage] = useState<GatewayUsageSummary | null>(null);
  const [quotaHistory, setQuotaHistory] = useState<QuotaSnapshot[]>([]);
  const [quotaHistoryPage, setQuotaHistoryPage] = useState(0);
  const [quotaMode, setQuotaMode] = useState<"daily" | "changes" | "all">("daily");
  const [quotaDayAttribution, setQuotaDayAttribution] = useState<
    Map<string, Array<{ agent: string; model: string; requests: number }>>
  >(new Map());
  const [accounts, setAccounts] = useState<ProviderAccount[]>([]);
  const [requestPage, setRequestPage] = useState<UsageRequestPage | null>(null);
  const [report, setReport] = useState<UsageReport | null>(null);
  const [chartMetric, setChartMetric] = useState<"tokens" | "cost" | "requests" | "speed" | "traffic">("tokens");
  const [chartType, setChartType] = useState<"bar" | "line">("bar");
  const [hoveredPoint, setHoveredPoint] = useState<{ bucket: string; x: number; y: number } | null>(null);
  const [splitBy, setSplitBy] = useState<"model" | "model_provider" | "provider" | "agent">("model");
  const [heatDays, setHeatDays] = useState<Array<{ day: string; tokens: number; requests: number; cost: number }>>([]);
  const [heatMonths, setHeatMonths] = useState<Array<{ column: number; label: string }>>([]);
  const [hoveredHeat, setHoveredHeat] = useState<{ day: string; tokens: number; requests: number; cost: number; x: number; y: number } | null>(null);
  const [requestPeriod, setRequestPeriod] = useState<"today" | "24h" | "7d" | "30d" | "all" | "custom">("today");
  const [hiddenColumns, setHiddenColumns] = useState<Set<string>>(new Set());
  const [columnsTouched, setColumnsTouched] = useState(false);
  const columnsTouchedRef = useRef(false);
  const [columnMenuOpen, setColumnMenuOpen] = useState(false);
  const columnMenuRef = useRef<HTMLDivElement | null>(null);
  const [customStart, setCustomStart] = useState("");
  const [customEnd, setCustomEnd] = useState("");
  const [requestOffset, setRequestOffset] = useState(0);
  const [requestPageSize, setRequestPageSize] = useState(5);
  const [requestJump, setRequestJump] = useState("");
  const [providerFilter, setProviderFilter] = useState("");
  const [protocolFilter, setProtocolFilter] = useState("");
  const [requestSort, setRequestSort] = useState<{ key: string; order: "asc" | "desc" }>({
    key: "created_at",
    order: "desc",
  });
  const [heatmapOpen, setHeatmapOpen] = useState(false);
  const [requestTick, setRequestTick] = useState(0);
  const [usageTab, setUsageTab] = useState<"overview" | "requests" | "sessions" | "context">("overview");
  const [refreshSeconds, setRefreshSeconds] = useState(5);
  const [refreshTick, setRefreshTick] = useState(0);
  const [requestStatus, setRequestStatus] = useState("");
  const [requestAgent, setRequestAgent] = useState("");
  const [requestModel, setRequestModel] = useState("");
  const [settings, setSettings] = useState<AppSettings | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [usageTick, setUsageTick] = useState(0);
  const [quotaBusy, setQuotaBusy] = useState(false);

  useEffect(() => {
    if (!refreshSeconds || settings?.lightweight_mode) return;
    const timer = window.setTimeout(() => setRefreshTick((value) => value + 1), refreshSeconds * 1000);
    return () => window.clearTimeout(timer);
  }, [refreshSeconds, refreshTick, settings?.lightweight_mode]);

  useEffect(() => {
    getAppSettings()
      .then(setSettings)
      .catch(() => undefined);
  }, []);

  useEffect(() => {
    if (usageTab !== "overview") return;
    let active = true;
    const apply = (snapshot: UsageOverviewCache) => {
      if (snapshot.controlUsage) setControlUsage(snapshot.controlUsage);
      if (snapshot.gatewayUsage) setGatewayUsage(snapshot.gatewayUsage);
      setAccounts(snapshot.accounts);
      setQuotaHistory(snapshot.quotaHistory);
    };
    const cached = getUsageOverviewCache();
    if (cached.ready) apply(cached);
    const request = cached.ready ? refreshUsageOverview() : ensureUsageOverview();
    request.then((snapshot) => {
      if (!active) return;
      apply(snapshot);
      if (!snapshot.controlUsage && !snapshot.gatewayUsage && snapshot.quotaHistory.length === 0) {
        setError("无法加载用量数据");
        window.setTimeout(() => setUsageTick((value) => value + 1), 3000);
      } else {
        setError(null);
      }
    });
    return () => {
      active = false;
    };
  }, [usageTick, refreshTick, usageTab]);

  const handleRefreshAll = async () => {
    setRefreshTick((value) => value + 1);
    await handleQuotaRefresh();
  };

  const handleQuotaRefresh = async () => {
    setQuotaBusy(true);
    try {
      await refreshProviderQuotas();
      const nextHistory = await listQuotaHistory({ limit: 500 });
      setQuotaHistory(nextHistory);
      setError(null);
    } catch (err) {
      setError(err instanceof Error ? err.message : "刷新配额失败");
    } finally {
      setQuotaBusy(false);
    }
  };

  const usage = gatewayUsage ?? controlUsage;
  const dayStart = settings?.day_start ?? 0;
  const uncachedOnly = settings?.in_uncached === true;
  const inputTokens = (input: number, cached: number) =>
    visibleInputTokens(input, cached, uncachedOnly);
  const csvOptions = {
    ...periodRange(requestPeriod, customStart, customEnd, dayStart),
    status: requestStatus || undefined,
    agent: requestAgent || undefined,
    model: requestModel || undefined,
    provider: providerFilter || undefined,
    protocol: protocolFilter || undefined,
  };
  const accountNames = new Map(accounts.map((account) => [account.id, account.name]));
  const accountProviders = new Map(accounts.map((account) => [account.id, account.provider]));
  const providers = [
    ...new Set([
      ...accounts.map((account) => account.provider),
      ...(usage?.providers ?? []).map((item) => item.provider),
    ]),
  ].sort();
  const quotaHistoryAscending = [...quotaHistory].sort((a, b) =>
    a.read_at.localeCompare(b.read_at)
  );
  type QuotaRow = QuotaSnapshot & { delta: number | null };
  const quotaRows: QuotaRow[] = [];
  if (quotaMode === "daily") {
    const groups = new Map<string, QuotaSnapshot[]>();
    for (const quota of quotaHistoryAscending) {
      const day = new Date(quota.read_at);
      const dayKey = Number.isNaN(day.getTime())
        ? quota.read_at.slice(0, 10)
        : `${day.getFullYear()}-${String(day.getMonth() + 1).padStart(2, "0")}-${String(day.getDate()).padStart(2, "0")}`;
      const key = `${quota.account_id}:${quota.window_name}:${dayKey}`;
      const bucket = groups.get(key) ?? [];
      bucket.push(quota);
      groups.set(key, bucket);
    }
    for (const bucket of groups.values()) {
      const first = bucket[0];
      const latest = bucket[bucket.length - 1];
      quotaRows.push({ ...latest, delta: latest.remaining - first.remaining });
    }
    quotaRows.sort((a, b) => b.read_at.localeCompare(a.read_at));
  } else {
    const previous = new Map<string, QuotaSnapshot>();
    const deltas = new Map<string, number | null>();
    const latestIds = new Set<string>();
    for (const quota of quotaHistoryAscending) {
      const key = `${quota.account_id}:${quota.window_name}`;
      const before = previous.get(key);
      deltas.set(quota.id, before ? quota.remaining - before.remaining : null);
      previous.set(key, quota);
      latestIds.add(quota.id);
    }
    const rows =
      quotaMode === "changes"
        ? quotaHistory.filter(
            (quota) => deltas.get(quota.id) !== 0 || latestIds.has(quota.id)
          )
        : quotaHistory;
    for (const quota of rows) {
      quotaRows.push({ ...quota, delta: deltas.get(quota.id) ?? null });
    }
  }
  const filteredQuotaHistory = providerFilter
    ? quotaRows.filter(
        (quota) => accountProviders.get(quota.account_id) === providerFilter
      )
    : quotaRows;
  const QUOTA_PAGE_SIZE = 10;
  const showWindowColumn = new Set(quotaRows.map((quota) => quota.window_name)).size > 1;
  const quotaDayKey = (quota: QuotaSnapshot) =>
    `${accountProviders.get(quota.account_id) ?? ""}:${quota.read_at.slice(0, 10)}`;
  type QuotaDisplayRow = QuotaRow & {
    agent: string;
    model: string;
    requests: number;
    rowKey: string;
  };
  const quotaDisplayRows: QuotaDisplayRow[] = filteredQuotaHistory.flatMap((quota) => {
    const pairs = quotaDayAttribution.get(quotaDayKey(quota)) ?? [];
    if (pairs.length === 0) {
      return [{ ...quota, agent: "—", model: "—", requests: 0, rowKey: quota.id }];
    }
    return pairs.map((pair) => ({
      ...quota,
      ...pair,
      rowKey: `${quota.id}:${pair.agent}:${pair.model}`,
    }));
  });
  const formatQuotaWindow = (name: string) =>
    name.startsWith("balance:")
      ? `余额（${name.split(":")[1] ?? ""}）`
      : name;
  const formatReadAt = (value: string) => {
    const date = new Date(value);
    if (Number.isNaN(date.getTime())) return value;
    const pad = (part: number) => String(part).padStart(2, "0");
    return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())} ${pad(date.getHours())}:${pad(date.getMinutes())}`;
  };
  const formatMoney = (value: number) =>
    `${usage?.currency ?? "USD"} ${value.toFixed(2)}`;
  const quotaDisplay = (quota: QuotaSnapshot) =>
    allowanceValue(quota, settings?.allowance_display === "left" ? "left" : "used");
  const formatNumber = (value: number) =>
    new Intl.NumberFormat(settings?.language === "zh" && settings?.number_units === "chinese" ? "zh-CN" : "en-US", {
      notation: "compact",
    }).format(value);

  useEffect(() => {
    if (quotaHistory.length === 0) return;
    const oldest = [...quotaHistory]
      .map((quota) => quota.read_at)
      .sort()[0]
      ?.slice(0, 10);
    if (!oldest) return;
    const today = new Date();
    const end = `${today.getFullYear()}-${String(today.getMonth() + 1).padStart(2, "0")}-${String(today.getDate()).padStart(2, "0")}`;
    const buildAttribution = (series: UsageReportSeriesRow[]) => {
      const attribution = new Map<
        string,
        Map<string, { agent: string; model: string; requests: number }>
      >();
      for (const row of series) {
        if (!row.provider) continue;
        const key = `${row.provider}:${row.bucket.slice(0, 10)}`;
        const agent = normalizeAgentName(row.client_name ?? "—");
        const model = row.model_resolved ? canonicalModelName(row.model_resolved) : "—";
        const pairKey = `${agent}\u0000${model}`;
        const pairs = attribution.get(key) ?? new Map();
        const current = pairs.get(pairKey) ?? { agent, model, requests: 0 };
        current.requests += row.requests;
        pairs.set(pairKey, current);
        attribution.set(key, pairs);
      }
      setQuotaDayAttribution(
        new Map(
          [...attribution].map(([key, pairs]) => [
            key,
            [...pairs.values()].sort((a, b) => b.requests - a.requests),
          ])
        )
      );
    };
    const cached = getUsageOverviewCache();
    if (cached.dailySeries.length > 0) {
      buildAttribution(cached.dailySeries);
      return;
    }
    fetchUsageReport({ start: `${oldest}T00:00:00`, end: `${end}T23:59:59` })
      .then((next) => buildAttribution(next.daily_series))
      .catch(() => undefined);
  }, [quotaHistory]);

  useEffect(() => {
    const range = periodRange(requestPeriod, customStart, customEnd, dayStart);
    const options = {
      start: range.start,
      end: range.end,
      status: requestStatus || undefined,
      agent: requestAgent || undefined,
      model: requestModel || undefined,
      provider: providerFilter || undefined,
      protocol: protocolFilter || undefined,
      sort: ({
        created_at: "time",
        cost_usd: "cost",
        duration_ms: "duration",
        input_tokens: "input",
        output_tokens: "output",
        model: "model",
        provider: "provider",
      } as Record<string, string>)[requestSort.key],
      order: requestSort.order,
    };
    let retried = false;
    const retry = () => {
      if (retried) return;
      retried = true;
      window.setTimeout(() => setRequestTick((value) => value + 1), 3000);
    };
    listUsageRequests({ ...options, limit: requestPageSize, offset: requestOffset })
      .then(setRequestPage)
      .catch(retry);
    fetchUsageReport({ ...options, provider: providerFilter || undefined, protocol: protocolFilter || undefined })
      .then((nextReport) => {
        setReport(nextReport);
        const byDay = new Map((nextReport.heatmap ?? nextReport.daily).map((item) => [item.bucket, item]));
        const today = new Date();
        const days: Array<{ day: string; tokens: number; requests: number; cost: number }> = [];
        for (let index = 370; index >= 0; index -= 1) {
          const date = new Date(today);
          date.setDate(today.getDate() - index);
          const key = localDateKey(date);
          const bucket = byDay.get(key);
          days.push({
            day: key,
            tokens: bucket?.total_tokens ?? 0,
            requests: bucket?.requests ?? 0,
            cost: bucket?.cost_usd ?? 0,
          });
        }
        setHeatDays(days);
        const months: Array<{ column: number; label: string }> = [];
        days.forEach((item, index) => {
          const date = new Date(`${item.day}T00:00:00`);
          if (index === 0 || date.getDate() === 1) {
            months.push({ column: Math.floor(index / 7), label: `${date.getMonth() + 1}月` });
          }
        });
        setHeatMonths(months);
      })
      .catch(retry);
  }, [requestPeriod, customStart, customEnd, dayStart, requestStatus, requestAgent, requestModel, providerFilter, protocolFilter, requestSort, requestOffset, requestTick, refreshTick, usageTab, requestPageSize]);

  const requestRows = requestPage?.requests ?? [];
  const autoHiddenColumns = (() => {
    const hidden = new Set<string>();
    const rows = requestPage?.requests ?? [];
    if (rows.length === 0) return hidden;
    if (rows.every((row) => !row.cache_write_tokens)) hidden.add("cache_write_tokens");
    if (rows.every((row) => row.ttft_ms == null && row.protocol !== "openai-embeddings")) {
      hidden.add("ttft_ms");
    }
    if (rows.every((row) => row.source !== "gateway" || !row.duration_ms)) hidden.add("speed");
    if (rows.every((row) => !row.cached_tokens)) hidden.add("cached_tokens");
    return hidden;
  })();
  const visibleColumns = REQUEST_COLUMNS.filter((column) =>
    columnsTouched ? !hiddenColumns.has(column.key) : !autoHiddenColumns.has(column.key)
  );
  const requestTotal = requestPage?.total ?? 0;
  const requestPageCount = Math.max(1, Math.ceil(requestTotal / requestPageSize));
  const requestCurrentPage = Math.floor(requestOffset / requestPageSize) + 1;
  const requestPageNumbers = (() => {
    const pages = new Set<number>([1, requestPageCount]);
    for (let page = requestCurrentPage - 1; page <= requestCurrentPage + 1; page += 1) {
      if (page >= 1 && page <= requestPageCount) pages.add(page);
    }
    return [...pages].sort((a, b) => a - b);
  })();
  const goToRequestPage = (page: number) => {
    const target = Math.min(Math.max(1, page), requestPageCount);
    setRequestOffset((target - 1) * requestPageSize);
    setRequestJump("");
  };
  const requestSummary = report?.summary ?? requestPage?.summary;
  const seriesRows = report?.hourly_series ?? [];
  const seriesGroup = (row: (typeof seriesRows)[number]) =>
    splitBy === "provider"
      ? row.provider
        ? displayProvider(row.provider)
        : "未指定供应商"
      : splitBy === "agent"
        ? normalizeAgentName(row.client_name ?? "未指定 Agent")
        : splitBy === "model_provider"
          ? `${row.model_resolved ? canonicalModelName(row.model_resolved) : "未指定模型"} · ${
              row.provider ? displayProvider(row.provider) : "未指定供应商"
            }`
          : row.model_resolved
            ? canonicalModelName(row.model_resolved)
            : "未指定模型";
  const metricValue = (row: {
    total_tokens: number; cost_usd: number; requests: number; output_tokens: number;
    duration_ms: number; gateway_output_tokens?: number; gateway_duration_ms?: number;
  }) =>
    chartMetric === "cost"
      ? row.cost_usd
      : chartMetric === "requests"
        ? row.requests
        : chartMetric === "speed"
          ? (row.gateway_duration_ms ?? 0) > 0
            ? (row.gateway_output_tokens ?? 0) / ((row.gateway_duration_ms ?? 0) / 1000)
            : 0
          : chartMetric === "traffic"
            ? row.total_tokens * 4
            : row.total_tokens;
  const bucketGroups = new Map<string, Map<string, {
    requests: number; total_tokens: number; input_tokens: number; output_tokens: number;
    cached_tokens: number; duration_ms: number; gateway_output_tokens: number;
    gateway_duration_ms: number; cost_usd: number;
  }>>();
  for (const row of seriesRows) {
    const key = seriesGroup(row);
    let groups = bucketGroups.get(row.bucket);
    if (!groups) {
      groups = new Map();
      bucketGroups.set(row.bucket, groups);
    }
    const current = groups.get(key) ?? { requests: 0, total_tokens: 0, input_tokens: 0, output_tokens: 0, cached_tokens: 0, duration_ms: 0, gateway_output_tokens: 0, gateway_duration_ms: 0, cost_usd: 0 };
    current.requests += row.requests;
    current.total_tokens += row.total_tokens;
    current.input_tokens += row.input_tokens;
    current.output_tokens += row.output_tokens;
    current.cached_tokens += row.cached_tokens;
    current.duration_ms += row.duration_ms;
    current.gateway_output_tokens += row.gateway_output_tokens ?? 0;
    current.gateway_duration_ms += row.gateway_duration_ms ?? 0;
    current.cost_usd += row.cost_usd;
    groups.set(key, current);
  }
  const activeBuckets = [...bucketGroups.keys()].sort();
  if (activeBuckets.length > 1) {
    const cursor = new Date(`${activeBuckets[0]}:00:00`);
    const last = new Date(`${activeBuckets[activeBuckets.length - 1]}:00:00`);
    while (cursor <= last) {
      const pad = (value: number) => String(value).padStart(2, "0");
      const key = `${cursor.getFullYear()}-${pad(cursor.getMonth() + 1)}-${pad(cursor.getDate())}T${pad(cursor.getHours())}`;
      if (!bucketGroups.has(key)) bucketGroups.set(key, new Map());
      cursor.setHours(cursor.getHours() + 1);
    }
  }
  const chartRows = [...bucketGroups.entries()]
    .sort(([a], [b]) => a.localeCompare(b))
    .map(([bucket, groups]) => {
      const segments = [...groups.entries()]
        .map(([label, values]) => ({ label, values, value: metricValue(values) }))
        .sort((a, b) => b.value - a.value);
      return {
        bucket,
        segments,
        total: segments.reduce((sum, segment) => sum + segment.value, 0),
        requests: segments.reduce((sum, segment) => sum + segment.values.requests, 0),
      };
    });
  const chartMax = Math.max(...chartRows.map((row) => row.total), 1);
  const groupTotals = new Map<string, {
    requests: number; total_tokens: number; input_tokens: number; output_tokens: number;
    cached_tokens: number; duration_ms: number; gateway_output_tokens: number;
    gateway_duration_ms: number; cost_usd: number;
  }>();
  for (const row of seriesRows) {
    const key = seriesGroup(row);
    const current = groupTotals.get(key) ?? { requests: 0, total_tokens: 0, input_tokens: 0, output_tokens: 0, cached_tokens: 0, duration_ms: 0, gateway_output_tokens: 0, gateway_duration_ms: 0, cost_usd: 0 };
    current.requests += row.requests;
    current.total_tokens += row.total_tokens;
    current.input_tokens += row.input_tokens;
    current.output_tokens += row.output_tokens;
    current.cached_tokens += row.cached_tokens;
    current.duration_ms += row.duration_ms;
    current.gateway_output_tokens += row.gateway_output_tokens ?? 0;
    current.gateway_duration_ms += row.gateway_duration_ms ?? 0;
    current.cost_usd += row.cost_usd;
    groupTotals.set(key, current);
  }
  const chartGroups = [...groupTotals.entries()]
    .map(([label, values]) => ({ label, values, value: metricValue(values) }))
    .sort((a, b) => b.value - a.value);
  const topGroupValue = Math.max(...chartGroups.map((group) => group.value), 1);
  const overviewBucket = providerFilter
    ? usage?.providers.find((item) => item.provider === providerFilter)
    : undefined;
  const chartColors = chartPalette(settings?.colorblind_safe);
  useEffect(() => {
    if (!columnMenuOpen) return;
    const onPointerDown = (event: MouseEvent) => {
      if (!columnMenuRef.current?.contains(event.target as Node)) setColumnMenuOpen(false);
    };
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === "Escape") setColumnMenuOpen(false);
    };
    document.addEventListener("mousedown", onPointerDown);
    document.addEventListener("keydown", onKeyDown);
    return () => {
      document.removeEventListener("mousedown", onPointerDown);
      document.removeEventListener("keydown", onKeyDown);
    };
  }, [columnMenuOpen]);

  const renderRequestCell = (request: (typeof requestRows)[number], key: string) => {
    const hit =
      request.cached_tokens && request.input_tokens + request.cached_tokens > 0
        ? (request.cached_tokens / (request.input_tokens + request.cached_tokens)) * 100
        : 0;
    const speed =
      request.source === "gateway" && request.duration_ms
        ? request.output_tokens / (request.duration_ms / 1000)
        : 0;
    switch (key) {
      case "created_at":
        return <td className="whitespace-nowrap px-3 py-2 font-mono text-[10px] text-text-secondary">{request.created_at.slice(11, 19)}</td>;
      case "client_name":
        return (
          <td className="whitespace-nowrap px-3 py-2">
            {normalizeAgentName(request.client_name ?? request.client ?? "—")}
          </td>
        );
      case "model": {
        const requested = canonicalModelName(request.model_requested ?? "—");
        const resolved = request.model_resolved
          ? canonicalModelName(request.model_resolved)
          : null;
        return (
          <td className="px-3 py-2 font-mono">
            {resolved && resolved !== requested ? (
              <span title={`${request.model_requested} → ${request.model_resolved}`}>
                {requested} → {resolved}
              </span>
            ) : (
              requested
            )}
          </td>
        );
      }
      case "provider":
        return (
          <td className="whitespace-nowrap px-3 py-2">
            {request.provider ? displayProvider(request.provider) : "—"}
          </td>
        );
      case "account_name":
        return <td className="whitespace-nowrap px-3 py-2">{request.account_name ?? "—"}</td>;
      case "protocol":
        return (
          <td className="px-3 py-2">
            {request.protocol === "openai-embeddings"
              ? "Embeddings"
              : request.protocol === "openai-chat"
                ? "Chat"
                : request.protocol === "openai-responses"
                  ? "Responses"
                  : request.protocol === "anthropic-messages"
                    ? "Messages"
                    : request.protocol === "gemini"
                      ? "Gemini"
                      : request.protocol ?? (request.source === "session" ? "会话日志" : "—")}
          </td>
        );
      case "usage_estimated":
        return (
          <td
            className="px-3 py-2"
            title={request.usage_estimated ? "上游未返回可用 usage，按 UTF-8 字节数 / 3 保守估算" : "上游返回的实际 usage"}
          >
            {request.usage_estimated ? "估算" : request.protocol ? "实际" : "—"}
          </td>
        );
      case "reasoning_effort":
        return (
          <td
            className="px-3 py-2"
            title={request.reasoning_effort ? `请求指定：${request.reasoning_effort}` : request.source === "session" ? "会话日志没有记录推理强度；按模型默认值显示" : "请求没有设置推理强度；按模型默认值显示"}
          >
            {request.reasoning_effort ?? "默认"}
          </td>
        );
      case "input_tokens":
        return <td className="px-3 py-2 tabular-nums">{formatNumber(inputTokens(request.input_tokens, request.cached_tokens ?? 0))}</td>;
      case "output_tokens":
        return (
          <td
            className="px-3 py-2 tabular-nums"
            title={request.protocol === "openai-embeddings" ? "嵌入请求没有输出 Token" : undefined}
          >
            {formatNumber(request.output_tokens)}
          </td>
        );
      case "cache_write_tokens":
        return <td className="px-3 py-2 tabular-nums" title="0 表示本次请求没有写入缓存">{formatNumber(request.cache_write_tokens ?? 0)}</td>;
      case "cached_tokens":
        return <td className="px-3 py-2 tabular-nums">{formatNumber(request.cached_tokens ?? 0)}</td>;
      case "cache_hit_rate":
        return <td className="px-3 py-2 tabular-nums">{hit.toFixed(2)}%</td>;
      case "cost_usd":
        return (
          <td className="px-3 py-2 tabular-nums">
            {request.unpriced || request.cost_usd === null ? (
              <span className="text-amber-600">未计价</span>
            ) : (
              `${request.cost_currency ?? "USD"} ${request.cost_usd > 0 && request.cost_usd < 0.0001 ? request.cost_usd.toExponential(2) : request.cost_usd.toFixed(4)}`
            )}
          </td>
        );
      case "ttft_ms":
        return (
          <td
            className="px-3 py-2 tabular-nums"
            title={request.ttft_ms != null ? "从发起请求到收到第一个响应片段" : request.protocol === "openai-embeddings" ? "非流式嵌入请求没有首字耗时" : request.stream ? (request.source === "session" ? "会话日志不记录首字耗时" : "该请求没有记录首字耗时（旧账本或上游未提供）") : "非流式请求没有首字耗时"}
          >
            {request.ttft_ms != null ? `${request.ttft_ms} ms` : request.protocol === "openai-embeddings" ? "非流式嵌入" : request.stream ? "未记录" : "非流式"}
          </td>
        );
      case "duration_ms":
        return <td className="px-3 py-2 tabular-nums">{request.duration_ms ? `${(request.duration_ms / 1000).toFixed(1)}s` : "—"}</td>;
      case "speed":
        return <td className="px-3 py-2 tabular-nums">{speed ? `${speed.toFixed(1)} tok/s` : "—"}</td>;
      case "status":
        return (
          <td className="px-3 py-2">
            <span className={request.status === "ok" ? "text-emerald-600" : "text-red-500"}>
              {statusLabel(request.status)}
            </span>
          </td>
        );
      default:
        return <td className="px-3 py-2">—</td>;
    }
  };
  const axisLabel = (value: number) => {
    if (value >= 1_000_000_000) {
      const scaled = value / 1_000_000_000;
      return `${scaled >= 10 ? scaled.toFixed(1) : scaled.toFixed(2)}B`;
    }
    if (value >= 1_000_000) {
      const scaled = value / 1_000_000;
      return `${scaled >= 10 ? scaled.toFixed(0) : scaled.toFixed(1)}M`;
    }
    if (value >= 1_000) return `${(value / 1_000).toFixed(value >= 10_000 ? 0 : 1)}K`;
    return value.toFixed(0);
  };
  const axisTicks = [1, 0.75, 0.5, 0.25, 0];
  const totalGroupValue = chartGroups.reduce((sum, group) => sum + group.value, 0);
  const metricLabel = (value: number) =>
    chartMetric === "cost"
      ? formatMoney(value)
      : chartMetric === "speed"
        ? `${value.toFixed(1)} tok/s`
        : chartMetric === "traffic"
          ? `${axisLabel(value)} B`
          : formatNumber(value);
  const tickEvery = Math.max(1, Math.ceil(chartRows.length / 6));
  const multiDay = new Set(chartRows.map((row) => row.bucket.slice(0, 10))).size > 1;
  const xLabel = (bucket: string) =>
    bucket.length === 13
      ? multiDay ? `${bucket.slice(5, 10)} ${bucket.slice(11, 13)}:00` : `${bucket.slice(11, 13)}:00`
      : bucket.slice(5);
  const tooltipValue = (value: number) =>
    chartMetric === "cost"
      ? formatMoney(value)
      : chartMetric === "speed"
        ? `${value.toFixed(1)} tok/s`
        : chartMetric === "requests"
          ? formatNumber(value)
          : axisLabel(value);
  const tooltipTitle = (bucket: string) =>
    bucket.length === 13
      ? `${bucket.slice(0, 10).replaceAll("-", "/")} ${bucket.slice(11, 13)}:00`
      : bucket.replaceAll("-", "/");
  const hoveredRow = chartRows.find((row) => row.bucket === hoveredPoint?.bucket) ?? null;
  const accountTotals = new Map<string, { provider: string; account_name: string; requests: number; total_tokens: number; cost_usd: number }>();
  const clientTotals = new Map<string, { client_name: string; requests: number; total_tokens: number; cost_usd: number }>();
  for (const item of report?.breakdown ?? []) {
    const provider = item.provider ?? "—";
    const accountName = item.account_name ?? "—";
    const accountKey = `${provider}/${accountName}`;
    const account = accountTotals.get(accountKey) ?? { provider, account_name: accountName, requests: 0, total_tokens: 0, cost_usd: 0 };
    account.requests += item.requests;
    account.total_tokens += item.total_tokens;
    account.cost_usd += item.cost_usd;
    accountTotals.set(accountKey, account);
    const clientName = item.client_name ?? "—";
    const client = clientTotals.get(clientName) ?? { client_name: clientName, requests: 0, total_tokens: 0, cost_usd: 0 };
    client.requests += item.requests;
    client.total_tokens += item.total_tokens;
    client.cost_usd += item.cost_usd;
    clientTotals.set(clientName, client);
  }
  const accountRows = [...accountTotals.values()].sort((a, b) => b.total_tokens - a.total_tokens);
  const clientRows = [...clientTotals.values()].sort((a, b) => b.total_tokens - a.total_tokens);

  const heatValue = (item: (typeof heatDays)[number]) =>
    chartMetric === "requests" ? item.requests : chartMetric === "cost" ? item.cost : item.tokens;
  const heatMax = Math.max(...heatDays.map(heatValue), 1);
  const heatDateLabel = (day: string) => {
    const date = new Date(`${day}T00:00:00`);
    const weekdays = ["周日", "周一", "周二", "周三", "周四", "周五", "周六"];
    return `${date.getFullYear()}年${date.getMonth() + 1}月${date.getDate()}日 ${weekdays[date.getDay()]}`;
  };
  const heatCurrency = usage?.currency === "CNY" ? "¥" : "$";

  return (
    <section className="p-6">
      <ManagementPageHeader />

      <div className="mb-3 flex flex-wrap items-center gap-2 text-xs text-text-secondary">
        <span className="text-text-secondary">时间：</span>
        {(["today", "24h", "7d", "30d", "all"] as const).map((period) => (
          <button key={period} type="button" onClick={() => { setRequestPeriod(period); setRequestOffset(0); }} className={`rounded-lg border px-2.5 py-1 text-xs ${requestPeriod === period ? "border-accent text-accent" : "border-border text-text-secondary hover:bg-sidebar"}`}>
            {{ today: "今天", "24h": "24 小时", "7d": "7 天", "30d": "30 天", all: "全部" }[period]}
          </button>
        ))}
        <button type="button" onClick={() => setRequestPeriod("custom")} className={`rounded-lg border px-2.5 py-1 text-xs ${requestPeriod === "custom" ? "border-accent text-accent" : "border-border text-text-secondary hover:bg-sidebar"}`}>自定义</button>
        {requestPeriod === "custom" && (
          <>
            <input type="date" value={customStart} onChange={(event) => setCustomStart(event.target.value)} className="rounded-lg border border-border bg-surface px-2 py-1 text-xs" />
            <input type="date" value={customEnd} onChange={(event) => setCustomEnd(event.target.value)} className="rounded-lg border border-border bg-surface px-2 py-1 text-xs" />
          </>
        )}
        <span className="mx-1 h-4 w-px bg-border" />
        <span>Provider：</span>
        <select
          value={providerFilter}
          onChange={(event) => { setProviderFilter(event.target.value); setRequestOffset(0); }}
          className="rounded-lg border border-border bg-surface px-2 py-1 text-xs"
        >
          <option value="">全部 Provider</option>
          {providers.map((provider) => (
            <option key={provider} value={provider}>
              {displayProvider(provider)}
            </option>
          ))}
        </select>
        <span>协议：</span>
        <select
          aria-label="入口协议"
          value={protocolFilter}
          onChange={(event) => { setProtocolFilter(event.target.value); setRequestOffset(0); }}
          className="rounded-lg border border-border bg-surface px-2 py-1 text-xs"
        >
          <option value="">全部协议</option>
          <option value="openai-chat">OpenAI Chat</option>
          <option value="openai-responses">OpenAI Responses</option>
          <option value="anthropic-messages">Anthropic Messages</option>
          <option value="gemini">Gemini</option>
          <option value="openai-embeddings">Embeddings</option>
        </select>
      </div>
      <div className="mb-5 flex flex-wrap items-center justify-between gap-2 rounded-lg border border-border bg-surface p-1">
        <div className="flex flex-wrap gap-1">
          {([
            ["overview", "总览"],
            ["requests", "调用明细"],
            ["sessions", "会话分析"],
            ["context", "上下文效率"],
          ] as const).map(([id, label]) => (
            <button
              key={id}
              type="button"
              onClick={() => setUsageTab(id)}
              className={`rounded-md px-3 py-1.5 text-sm ${
                usageTab === id ? "bg-accent font-medium text-white" : "text-text-secondary hover:bg-sidebar hover:text-text"
              }`}
            >
              {label}
            </button>
          ))}
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <button type="button" onClick={() => void handleRefreshAll()} disabled={quotaBusy} className="rounded-lg border border-border px-3 py-1.5 text-sm hover:bg-sidebar disabled:opacity-50">{quotaBusy ? "刷新中…" : "刷新"}</button>
          <select value={refreshSeconds} onChange={(event) => setRefreshSeconds(Number(event.target.value))} className="rounded-lg border border-border bg-surface px-2 py-1.5 text-sm" title="刷新周期">
            <option value={5}>5 秒</option><option value={10}>10 秒</option><option value={30}>30 秒</option><option value={60}>1 分钟</option><option value={300}>5 分钟</option><option value={900}>15 分钟</option><option value={1800}>30 分钟</option><option value={0}>关闭</option>
          </select>
          <Link href="/?tab=runs" className="rounded-lg border border-border px-3 py-1.5 text-sm hover:bg-sidebar">全部运行记录</Link>
        </div>
      </div>

      <div>
        <div className={usageTab === "requests" ? "" : "hidden"}>
        <div className="mb-3 flex flex-wrap items-center gap-2">
          <span className="mx-1 h-4 w-px bg-border" />
          <span className="text-text-secondary">状态：</span>
          {(["", "failed", "retry_success"] as const).map((status) => (
            <button key={status || "all"} type="button" onClick={() => { setRequestStatus(status); setRequestOffset(0); }} className={`rounded-lg border px-2.5 py-1 text-xs ${requestStatus === status ? "border-accent text-accent" : "border-border text-text-secondary hover:bg-sidebar"}`}>
              {status === "" ? "全部状态" : status === "failed" ? "失败" : "重试后成功"}
            </button>
          ))}
          <span className="mx-1 h-4 w-px bg-border" />
          <select value={requestAgent} onChange={(event) => { setRequestAgent(event.target.value); setRequestOffset(0); }} className="rounded-lg border border-border bg-surface px-2 py-1 text-xs">
            <option value="">全部 Agent</option>
            {(report?.filters?.agents ?? []).map((item) => (
              <option key={item} value={item}>{normalizeAgentName(item)}</option>
            ))}
          </select>
          <select value={requestModel} onChange={(event) => { setRequestModel(event.target.value); setRequestOffset(0); }} className="rounded-lg border border-border bg-surface px-2 py-1 text-xs">
            <option value="">全部模型</option>
            {(report?.filters?.models ?? []).map((item) => (
              <option key={item} value={item}>{canonicalModelName(item)}</option>
            ))}
          </select>
          <span className="flex-1" />
          <label className="flex items-center gap-1 text-text-secondary">
            每页
            <select
              value={requestPageSize}
              onChange={(event) => {
                setRequestPageSize(Number(event.target.value));
                setRequestOffset(0);
              }}
              className="rounded-lg border border-border bg-surface px-2 py-1 text-xs"
            >
              {[5, 10, 20].map((size) => <option key={size} value={size}>{size}</option>)}
            </select>
            条
          </label>
          <button
            type="button"
            onClick={() => {
              const periodLabel = { today: "今天", "24h": "24 小时", "7d": "7 天", "30d": "30 天", all: "全部", custom: "自定义" }[requestPeriod];
              const scope = `导出当前筛选：${periodLabel}${requestStatus ? ` · ${requestStatus}` : ""}${requestAgent ? ` · Agent ${requestAgent}` : ""}${requestModel ? ` · 模型 ${requestModel}` : ""}${providerFilter ? ` · Provider ${providerFilter}` : ""}${protocolFilter ? ` · 协议 ${protocolFilter}` : ""}，共 ${requestTotal} 条。继续？`;
              if (!window.confirm(scope)) return;
              void downloadUsageCsv(csvOptions).catch((reason) => setError(reason instanceof Error ? reason.message : "导出失败"));
            }}
            className="rounded-lg border border-border px-3 py-1.5 text-xs hover:bg-sidebar"
          >
            导出 CSV
          </button>
        </div>

        <p className="mb-2 text-xs text-text-secondary">
          {(requestSummary?.gateway_requests ?? 0) > 0
            ? `数据源：Gateway ${requestSummary?.gateway_requests ?? 0} 条 · 会话日志 ${requestSummary?.session_requests ?? 0} 条`
            : `数据源：会话日志 ${requestSummary?.session_requests ?? 0} 条（未经过 Gateway）`}
          ；被拒绝的请求计入请求数，但不计费。
        </p>
          <div className="mb-3 flex flex-wrap items-center gap-2 rounded-lg border border-border bg-surface px-4 py-2 text-xs text-text-secondary">
            <span>{overviewBucket?.requests ?? requestSummary?.requests ?? 0} 条请求</span>
            <span>·</span>
            <span>{formatNumber((requestSummary?.input_tokens ?? 0) + (requestSummary?.output_tokens ?? 0))} 计费 token</span>
            <span>·</span>
            <span>{formatMoney(overviewBucket?.cost_usd ?? requestSummary?.cost_usd ?? 0)}</span>
            <span>·</span>
            <span>Gateway {requestSummary?.gateway_requests ?? 0} / 会话 {requestSummary?.session_requests ?? 0}</span>
          </div>
        </div>
        <div className={usageTab === "overview" ? "" : "hidden"}>
        <div className="mb-3 grid overflow-hidden rounded-lg border border-border bg-surface sm:grid-cols-2 xl:grid-cols-5">
          <div className="px-4 py-4">
            <p className="text-xs text-text-secondary" title="输入 + 输出 + 缓存读取（含缓存）">Token（含缓存）</p>
            <p className="mt-1 text-3xl font-semibold tabular-nums">{formatNumber(overviewBucket?.total_tokens ?? requestSummary?.total_tokens ?? 0)}</p>
            <p className="mt-1 text-xs text-text-secondary">{uncachedOnly ? "未缓存输入" : "输入"} {formatNumber(inputTokens(requestSummary?.input_tokens ?? 0, requestSummary?.cached_tokens ?? 0))} · 输出 {formatNumber(requestSummary?.output_tokens ?? 0)} · 缓存 {formatNumber(requestSummary?.cached_tokens ?? 0)}</p>
          </div>
          <div className="border-t border-border px-4 py-4 sm:border-l sm:border-t-0">
            <p className="text-xs text-text-secondary">请求</p>
            <p className="mt-1 text-3xl font-semibold tabular-nums">{overviewBucket?.requests ?? requestSummary?.requests ?? 0}</p>
            <p className="mt-1 text-xs text-text-secondary">{requestSummary?.requests ? "全部请求" : "没有失败"}</p>
          </div>
          <div className="border-t border-border px-4 py-4 sm:border-l sm:border-t-0">
            <p className="text-xs text-text-secondary">费用</p>
            <p className="mt-1 text-3xl font-semibold tabular-nums text-emerald-600">{formatMoney(overviewBucket?.cost_usd ?? requestSummary?.cost_usd ?? 0)}</p>
            <p className="mt-1 text-xs text-text-secondary">{(requestSummary?.unpriced_requests ?? 0) > 0 ? `按模型价格估算 · ${requestSummary?.unpriced_requests} 条未计价` : "按模型价格估算"}</p>
          </div>
          <div className="border-t border-border px-4 py-4 sm:border-l sm:border-t-0">
            <p className="text-xs text-text-secondary" title="缓存读取 /（输入 + 缓存读取）">缓存命中率</p>
            <p className="mt-1 text-3xl font-semibold tabular-nums">{(requestSummary?.cache_hit_rate ?? 0).toFixed(1)}%</p>
            <div className="mt-2 h-1.5 overflow-hidden rounded-full bg-border">
              <div className="h-full rounded-full bg-emerald-500" style={{ width: `${Math.min(100, requestSummary?.cache_hit_rate ?? 0)}%` }} />
            </div>
            <p className="mt-1 text-[11px] text-text-secondary">缓存占比（缓存 ÷ 输入 + 缓存）</p>
          </div>
          <div className="border-t border-border px-4 py-4 sm:border-l sm:border-t-0">
            <p className="text-xs text-text-secondary">输出速度</p>
            <p className="mt-1 text-3xl font-semibold tabular-nums">{requestSummary && requestSummary.duration_ms > 0 ? `${((requestSummary.timed_output_tokens ?? 0) / (requestSummary.duration_ms / 1000)).toFixed(1)}` : "—"}</p>
            <p
              className="mt-1 text-xs text-text-secondary"
              title="会话日志不记录流式耗时；只有经过 Gateway 的流式请求才能计算输出速度"
            >
              {requestSummary && requestSummary.duration_ms > 0
                ? "tok/s · 按 Gateway 耗时估算"
                : "会话日志无流式耗时；仅 Gateway 可计时"}
            </p>
          </div>
        </div>

        <div className="mb-3 rounded-lg border border-border bg-surface p-4">
          <div className="flex flex-wrap items-center gap-2">
            <div className="flex rounded-lg border border-border bg-sidebar p-0.5">
              {(["tokens", "cost", "requests", "speed", "traffic"] as const).map((metric) => (
                <button key={metric} type="button" onClick={() => setChartMetric(metric)} className={`rounded-md px-3 py-1 text-xs ${chartMetric === metric ? "bg-surface font-medium shadow-sm" : "text-text-secondary hover:text-text"}`}>
                  {{ tokens: "Token", cost: "费用", requests: "请求", speed: "速度", traffic: "流量" }[metric]}
                </button>
              ))}
            </div>
            <div className="flex rounded-lg border border-border bg-sidebar p-0.5">
              <button type="button" onClick={() => setChartType("bar")} className={`rounded-md px-2 py-1 ${chartType === "bar" ? "bg-surface shadow-sm" : "text-text-secondary"}`} title="柱状图">
                <svg viewBox="0 0 16 16" className="h-3.5 w-3.5" fill="currentColor"><rect x="2" y="7" width="3" height="7" rx="1" /><rect x="7" y="3" width="3" height="11" rx="1" /><rect x="12" y="9" width="2" height="5" rx="1" /></svg>
              </button>
              <button type="button" onClick={() => setChartType("line")} className={`rounded-md px-2 py-1 ${chartType === "line" ? "bg-surface shadow-sm" : "text-text-secondary"}`} title="折线图">
                <svg viewBox="0 0 16 16" className="h-3.5 w-3.5" fill="none" stroke="currentColor" strokeWidth="1.5"><path d="M2 12l4-5 3 3 5-7" /></svg>
              </button>
            </div>
            <span className="ml-1 text-xs text-text-secondary">拆分维度</span>
            <div className="flex flex-wrap gap-1">
              {(["model", "model_provider", "provider", "agent"] as const).map((dimension) => (
                <button key={dimension} type="button" onClick={() => setSplitBy(dimension)} className={`rounded-lg px-2.5 py-1 text-xs ${splitBy === dimension ? "bg-sidebar font-medium" : "text-text-secondary"}`}>
                  {{ model: "模型", model_provider: "模型 · 供应商", provider: "供应商", agent: "Agent" }[dimension]}
                </button>
              ))}
            </div>
          </div>

          <div className="mt-4 flex flex-col gap-6 lg:flex-row">
            <div className="min-w-0 flex-1">
              <div className="flex h-60 gap-2">
                <div className="flex w-10 flex-col justify-between pb-5 text-right text-[10px] tabular-nums text-text-secondary">
                  {axisTicks.map((tick) => <span key={tick}>{axisLabel(chartMax * tick)}</span>)}
                </div>
                <div className="relative min-w-0 flex-1">
                  <div className="absolute inset-x-0 bottom-5 top-0 flex flex-col justify-between">
                    {axisTicks.map((tick) => <div key={tick} className="border-t border-dashed border-border/70" />)}
                  </div>
                  {chartType === "bar" ? (
                    <div className="absolute inset-x-0 bottom-5 top-0 flex items-end gap-1 px-1">
                      {chartRows.map((row) => (
                        <div
                          key={row.bucket}
                          className="group relative flex h-full max-w-10 flex-1 items-end"
                          onMouseEnter={(event) => setHoveredPoint({ bucket: row.bucket, x: event.clientX, y: event.clientY })}
                          onMouseMove={(event) => setHoveredPoint({ bucket: row.bucket, x: event.clientX, y: event.clientY })}
                          onMouseLeave={() => setHoveredPoint(null)}
                        >
                          <div className="absolute inset-x-0 bottom-0 top-0 rounded-sm bg-text/5 opacity-0 transition-opacity group-hover:opacity-100" />
                          <div className="relative flex h-full w-full flex-col-reverse overflow-hidden rounded-t-sm">
                            {row.segments.map((segment) => {
                              const colorIndex = chartGroups.findIndex((group) => group.label === segment.label);
                              return <div key={segment.label} style={{ height: `${(segment.value / chartMax) * 100}%`, backgroundColor: chartColors[Math.max(0, colorIndex) % chartColors.length] }} />;
                            })}
                          </div>
                        </div>
                      ))}
                    </div>
                  ) : (
                    <svg viewBox="0 0 600 200" preserveAspectRatio="none" className="absolute inset-x-0 bottom-5 top-0 w-full text-accent">
                      {chartRows.length > 1 && (
                        <polyline fill="none" stroke="currentColor" strokeWidth="2" vectorEffect="non-scaling-stroke" points={chartRows.map((row, index) => `${(index / (chartRows.length - 1)) * 600},${200 - (row.total / chartMax) * 195}`).join(" ")} />
                      )}
                    </svg>
                  )}
                  {hoveredRow && hoveredPoint && (
                    <div
                      className="pointer-events-none fixed z-50 w-64 rounded-xl border border-border bg-surface p-3 shadow-xl"
                      style={{ left: Math.min(window.innerWidth - 280, hoveredPoint.x + 16), top: Math.max(12, hoveredPoint.y - 190) }}
                    >
                      <p className="text-sm font-semibold tabular-nums">{tooltipTitle(hoveredRow.bucket)}</p>
                      <div className="mt-2 space-y-1.5">
                        {hoveredRow.segments.slice(0, 5).map((segment) => {
                          const colorIndex = chartGroups.findIndex((group) => group.label === segment.label);
                          return (
                            <div key={segment.label} className="flex items-center justify-between gap-3 text-xs">
                              <span className="flex min-w-0 items-center gap-1.5">
                                <span className="h-2.5 w-2.5 shrink-0 rounded-sm" style={{ backgroundColor: chartColors[Math.max(0, colorIndex) % chartColors.length] }} />
                                <span className="truncate">{segment.label}</span>
                              </span>
                              <span className="shrink-0 tabular-nums text-text-secondary">{tooltipValue(segment.value)}</span>
                            </div>
                          );
                        })}
                      </div>
                      <div className="mt-2 flex items-center justify-between border-t border-border pt-2 text-xs text-text-secondary">
                        <span>合计</span>
                        <span className="tabular-nums">{tooltipValue(hoveredRow.total)} · {hoveredRow.requests} 个请求</span>
                      </div>
                    </div>
                  )}
                  <div className="absolute inset-x-0 bottom-0 flex h-4 gap-1 px-1 text-[10px] text-text-secondary">
                    {chartRows.map((row, index) => (
                      <div key={row.bucket} className="max-w-10 flex-1 text-center">
                        {index % tickEvery === 0 ? xLabel(row.bucket) : ""}
                      </div>
                    ))}
                  </div>
                  {chartRows.length === 0 && <p className="absolute inset-0 flex items-center justify-center text-xs text-text-secondary">当前范围内没有请求。</p>}
                </div>
              </div>
            </div>

            <div className={chartGroups.length > 1 ? "w-full shrink-0 border-border lg:w-80 lg:border-l lg:pl-5" : "hidden"}>
              {chartGroups.slice(0, 5).map((group, index) => {
                const hitRate = group.values.input_tokens + group.values.cached_tokens > 0 ? group.values.cached_tokens / (group.values.input_tokens + group.values.cached_tokens) * 100 : 0;
                return (
                  <div key={group.label} className="mb-4 last:mb-0">
                    <div className="flex items-center justify-between gap-3 text-sm">
                      <span className="flex min-w-0 items-center gap-2">
                        <span className="h-2.5 w-2.5 shrink-0 rounded-sm" style={{ backgroundColor: chartColors[index % chartColors.length] }} />
                        <span className="truncate font-medium">{group.label}</span>
                      </span>
                      <span className="shrink-0 tabular-nums font-semibold">{metricLabel(group.value)}</span>
                    </div>
                    <div className="mt-2 h-1.5 overflow-hidden rounded-full bg-sidebar">
                      <div className="h-full rounded-full" style={{ width: `${(group.value / topGroupValue) * 100}%`, backgroundColor: chartColors[index % chartColors.length] }} />
                    </div>
                    <p className="mt-1.5 text-xs text-text-secondary">
                      {group.values.requests} 个请求 · {formatMoney(group.values.cost_usd)} · 命中率 {hitRate.toFixed(1)}% · {totalGroupValue > 0 ? ((group.value / totalGroupValue) * 100).toFixed(0) : 0}%
                    </p>
                  </div>
                );
              })}
              {chartGroups.length === 0 && <p className="text-xs text-text-secondary">当前范围内没有请求。</p>}
            </div>
          </div>
        </div>

        <div className="mb-3 rounded-lg border border-border bg-surface p-3">
          <div className="mb-2 flex flex-wrap items-center justify-between gap-2">
            <h3 className="text-xs font-medium">用量热力图 · 最近 53 周</h3>
            <div className="flex items-center gap-1">
              <button
                type="button"
                onClick={() => setHeatmapOpen((open) => !open)}
                className="rounded border border-border px-2 py-0.5 text-[10px] text-text-secondary hover:bg-sidebar"
              >
                {heatmapOpen ? "收起" : "展开"}
              </button>
              {(["tokens", "requests", "cost"] as const).map((metric) => (
                <button key={metric} type="button" onClick={() => setChartMetric(metric)} className={`rounded border px-2 py-0.5 text-[10px] ${chartMetric === metric ? "border-accent text-accent" : "border-border text-text-secondary"}`}>
                  {{ tokens: "Token", requests: "请求", cost: "费用" }[metric]}
                </button>
              ))}
            </div>
          </div>
          {heatmapOpen && (
          <div className="flex gap-2">
            <div className="flex h-[74px] flex-col justify-between text-[9px] text-text-secondary">
              <span>周一</span>
              <span>周三</span>
              <span>周五</span>
              <span>周日</span>
            </div>
            <div className="min-w-0 flex-1 overflow-x-auto">
              <div className="mb-1 grid grid-cols-[repeat(53,minmax(0,1fr))] text-[9px] text-text-secondary">
                {Array.from({ length: 53 }, (_, column) => (
                  <span key={column} className="whitespace-nowrap">{heatMonths.find((month) => month.column === column)?.label ?? ""}</span>
                ))}
              </div>
              <div className="grid grid-flow-col grid-rows-7 gap-0.5">
                {heatDays.map((item) => (
                  <div
                    key={item.day}
                    className="h-2.5 w-2.5 rounded-[2px] bg-accent"
                    style={{ opacity: heatValue(item) ? 0.25 + (heatValue(item) / heatMax) * 0.75 : 0.08 }}
                    onMouseEnter={(event) => setHoveredHeat({ ...item, x: event.clientX, y: event.clientY })}
                    onMouseMove={(event) => setHoveredHeat({ ...item, x: event.clientX, y: event.clientY })}
                    onMouseLeave={() => setHoveredHeat(null)}
                  />
                ))}
              </div>
            </div>
          </div>
          )}
          {hoveredHeat && (
            <div
              className="pointer-events-none fixed z-50 w-72 rounded-xl border border-border bg-surface p-3 shadow-xl"
              style={{ left: Math.min(window.innerWidth - 300, hoveredHeat.x + 16), top: Math.max(12, hoveredHeat.y - 100) }}
            >
              <p className="text-sm font-semibold">{heatDateLabel(hoveredHeat.day)}</p>
              <p className="mt-1.5 text-xs text-text-secondary">
                {formatNumber(hoveredHeat.tokens)} token · {hoveredHeat.requests.toLocaleString("en-US")} 个请求 · ≈{heatCurrency}{hoveredHeat.cost.toFixed(2)}
              </p>
            </div>
          )}
        </div>

        <div className="mb-3 grid gap-2 sm:grid-cols-3">
          <div className="rounded-lg border border-border bg-surface px-4 py-3"><p className="text-xs text-text-secondary">全部请求</p><p className="mt-1 text-xl font-semibold">{overviewBucket?.requests ?? requestSummary?.requests ?? 0}</p><p className="text-xs text-text-secondary">{formatNumber((requestSummary?.input_tokens ?? 0) + (requestSummary?.output_tokens ?? 0))} 计费 token（不含缓存）</p></div>
          <div className="rounded-lg border border-border bg-surface px-4 py-3"><p className="text-xs text-text-secondary" title="本机 OpenTalos API 调用，计入 Gateway 账本">经过 Gateway</p><p className="mt-1 text-xl font-semibold">{requestSummary?.gateway_requests ?? 0}</p><p className="text-xs text-text-secondary">OpenTalos 账本</p></div>
          <div className="rounded-lg border border-border bg-surface px-4 py-3"><p className="text-xs text-text-secondary" title="Codex / Claude / Pi 的本地会话日志，未调用 Gateway">不经过 Gateway</p><p className="mt-1 text-xl font-semibold">{requestSummary?.session_requests ?? 0}</p><p className="text-xs text-text-secondary">Codex / Claude / Pi 会话日志</p></div>
        </div>

        <div className={accountRows.length <= 1 && clientRows.length <= 1 ? "mb-3" : "mb-3 grid gap-2 lg:grid-cols-2"}>
        <div>
          <h2 className="mb-2 flex flex-wrap items-center gap-2 text-sm font-medium">
            调用记录 · Provider 账号
            {accountRows.length <= 1 && clientRows.length <= 1 && clientRows[0] && (
              <span className="text-xs font-normal text-text-secondary">客户端 {clientRows[0].client_name}</span>
            )}
          </h2>
          <div className="overflow-hidden rounded-lg border border-border bg-surface">
            {accountRows.length === 0 ? (
              <p className="px-4 py-8 text-sm text-text-secondary">还没有账号用量。</p>
            ) : (
              accountRows.map((account, index) => (
                <div
                  key={`${account.provider}/${account.account_name}`}
                  className={`grid grid-cols-[minmax(0,1fr)_auto_auto] gap-3 px-4 py-3 text-sm ${
                    index ? "border-t border-border" : ""
                  }`}
                >
                  <span className="truncate">
                    {displayProvider(account.provider)}/{account.account_name}
                  </span>
                  <span className="text-xs text-text-secondary">
                    {account.requests} req
                  </span>
                  <span className="tabular-nums">
                    {formatNumber(account.total_tokens)}
                    <span className="ml-2 text-xs text-text-secondary">
                      {formatMoney(account.cost_usd ?? 0)}
                    </span>
                  </span>
                </div>
              ))
            )}
          </div>
        </div>

        <div className={accountRows.length <= 1 && clientRows.length <= 1 ? "hidden" : ""}>
          <h2 className="mb-2 text-sm font-medium">调用记录 · 客户端</h2>
          <div className="overflow-hidden rounded-lg border border-border bg-surface">
            {clientRows.length === 0 ? (
              <p className="px-4 py-8 text-sm text-text-secondary">还没有客户端调用。</p>
            ) : (
              clientRows.map((client, index) => (
                <div
                  key={client.client_name}
                  className={`grid grid-cols-[minmax(0,1fr)_auto_auto] gap-3 px-4 py-3 text-sm ${
                    index ? "border-t border-border" : ""
                  }`}
                >
                  <span className="truncate">{normalizeAgentName(client.client_name)}</span>
                  <span className="text-xs text-text-secondary">{client.requests} req</span>
                  <span className="tabular-nums">
                    {formatNumber(client.total_tokens)}
                    <span className="ml-2 text-xs text-text-secondary">
                      {formatMoney(client.cost_usd ?? 0)}
                    </span>
                  </span>
                </div>
              ))
            )}
          </div>
        </div>
      </div>



        </div>
        <div className={usageTab === "requests" ? "" : "hidden"}>
        <div className="mb-2 flex items-center justify-end">
          <div className="relative" ref={columnMenuRef}>
            <button
              type="button"
              onClick={() => setColumnMenuOpen((open) => !open)}
              className="rounded-lg border border-border px-2.5 py-1 text-xs text-text-secondary hover:bg-sidebar"
            >
              显示列 {visibleColumns.length}/{REQUEST_COLUMNS.length}
            </button>
            {columnMenuOpen && (
              <div className="absolute right-0 z-30 mt-1 max-h-72 w-48 overflow-y-auto rounded-lg border border-border bg-surface p-2 shadow-xl">
                {REQUEST_COLUMNS.map((column) => (
                  <label key={column.key} className="flex items-center gap-2 px-1 py-1 text-xs">
                    <input
                      type="checkbox"
                      checked={
                        columnsTouched
                          ? !hiddenColumns.has(column.key)
                          : !autoHiddenColumns.has(column.key)
                      }
                      onChange={(event) => {
                        setColumnsTouched(true);
                        setHiddenColumns((current) => {
                          const next = new Set(
                            columnsTouchedRef.current ? current : autoHiddenColumns
                          );
                          columnsTouchedRef.current = true;
                          if (event.target.checked) next.delete(column.key);
                          else next.add(column.key);
                          return next;
                        });
                      }}
                    />
                    {column.label}
                  </label>
                ))}
              </div>
            )}
          </div>
        </div>
        <div className="max-h-[60vh] overflow-auto rounded-lg border border-border bg-surface">
          <table className="w-max min-w-full table-auto text-xs [&_td]:whitespace-nowrap">
            <thead>
              <tr className="sticky top-0 z-10 border-b border-border bg-surface text-left text-[13px] text-text-secondary">
                {visibleColumns.map((column) => (
                  <th
                    key={column.key}
                    scope="col"
                    aria-sort={requestSort.key === column.key ? (requestSort.order === "asc" ? "ascending" : "descending") : undefined}
                    className="px-3 py-2 font-medium"
                    title={
                      column.key === "reasoning_effort"
                        ? "「默认」表示请求没有指定；会话日志不含该字段"
                        : column.key === "ttft_ms"
                          ? "会话日志不记录首字耗时；非流式请求显示「非流式」"
                          : undefined
                    }
                  >
                    {REQUEST_SORT_KEYS.has(column.key) ? (
                      <button
                        type="button"
                        onClick={() => {
                          setRequestSort((current) => ({
                            key: column.key,
                            order: current.key === column.key && current.order === "desc" ? "asc" : "desc",
                          }));
                          setRequestOffset(0);
                        }}
                        className="inline-flex items-center gap-1 hover:text-text"
                      >
                        {column.label}
                        {requestSort.key === column.key && (
                          <span className="text-[10px]">{requestSort.order === "asc" ? "↑" : "↓"}</span>
                        )}
                      </button>
                    ) : (
                      column.label
                    )}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {requestRows.map((request) => {
                return (
                  <tr key={request.id} className="border-b border-border last:border-0">
                    {visibleColumns.map((column) => (
                      <Fragment key={column.key}>{renderRequestCell(request, column.key)}</Fragment>
                    ))}
                  </tr>
                );
              })}
            </tbody>
          </table>
          {requestRows.length === 0 && (
            error ? (
              <div className="px-4 py-8 text-sm text-text-secondary">
                <p className="font-medium text-red-500">无法加载请求数据：{error}</p>
                <p className="mt-1">请确认 API / Gateway 服务已启动，或稍后重试。</p>
                <button
                  type="button"
                  onClick={() => setRequestTick((value) => value + 1)}
                  className="mt-3 rounded-lg border border-border px-3 py-1.5 text-xs hover:bg-sidebar"
                >
                  重试
                </button>
              </div>
            ) : (
              <p className="px-4 py-8 text-sm text-text-secondary">
                当前筛选没有匹配的请求。可放宽时间范围，或清除状态 / Agent / Provider / 模型筛选。
              </p>
            )
          )}
          <div className="flex items-center justify-between border-t border-border px-4 py-2 text-xs text-text-secondary">
            <button type="button" onClick={() => goToRequestPage(requestCurrentPage - 1)} disabled={requestCurrentPage === 1} className="rounded border border-border px-2 py-1 disabled:opacity-40">上一页</button>
            {requestPageNumbers.map((page, index) => {
              const previous = requestPageNumbers[index - 1];
              return (
                <span key={page} className="flex items-center gap-1">
                  {previous !== undefined && page - previous > 1 && <span className="text-text-secondary">…</span>}
                  <button
                    type="button"
                    onClick={() => goToRequestPage(page)}
                    className={`min-w-7 rounded border px-2 py-1 ${page === requestCurrentPage ? "border-accent text-accent" : "border-border hover:bg-sidebar"}`}
                  >
                    {page}
                  </button>
                </span>
              );
            })}
            <button type="button" onClick={() => goToRequestPage(requestCurrentPage + 1)} disabled={requestCurrentPage >= requestPageCount} className="rounded border border-border px-2 py-1 disabled:opacity-40">下一页</button>
            <span className="text-text-secondary">第 {requestOffset + 1}-{Math.min(requestOffset + requestPageSize, requestTotal)} 条，共 {requestTotal} 条</span>
            <label className="flex items-center gap-1">
              跳至
              <input
                type="text"
                inputMode="numeric"
                value={requestJump}
                onChange={(event) => setRequestJump(event.target.value.replace(/\D/g, ""))}
                onKeyDown={(event) => {
                  if (event.key === "Enter") goToRequestPage(Number(requestJump) || 1);
                }}
                className="h-7 w-12 rounded border border-border bg-surface px-1 text-center"
              />
              / {requestPageCount} 页
              <button type="button" onClick={() => goToRequestPage(Number(requestJump) || 1)} className="rounded border border-border px-2 py-1 hover:bg-sidebar">跳转</button>
            </label>
          </div>
        </div>
      </div>

        </div>
      <div className={usageTab === "context" ? "" : "hidden"}>
        <ContextPanel
          refreshTick={refreshTick}
          active={usageTab === "context"}
          dayStart={dayStart}
          range={periodRange(requestPeriod, customStart, customEnd, dayStart)}
          provider={providerFilter}
        />
      </div>

      <div className={usageTab === "sessions" ? "" : "hidden"}>
        <SessionsPanel
          refreshTick={refreshTick}
          active={usageTab === "sessions"}
          dayStart={dayStart}
          range={periodRange(requestPeriod, customStart, customEnd, dayStart)}
          provider={providerFilter}
        />
      </div>

      <div className={usageTab === "overview" ? "mt-6" : "hidden"}>
        <div className="mb-2 flex flex-wrap items-center justify-between gap-2">
          <h2 className="text-sm font-medium">额度消耗记录</h2>
          <div className="flex flex-wrap items-center gap-2 text-xs text-text-secondary">
            <select
              value={quotaMode}
              onChange={(event) => {
                setQuotaMode(event.target.value as "daily" | "changes" | "all");
                setQuotaHistoryPage(0);
              }}
              title="显示方式"
              className="h-8 rounded-lg border border-border bg-surface px-2 text-xs"
            >
              <option value="daily">按天聚合</option>
              <option value="changes">仅变化</option>
              <option value="all">全部快照</option>
            </select>
          </div>
        </div>
        {filteredQuotaHistory.length === 0 ? (
          <p className="text-sm text-text-secondary">还没有历史快照。</p>
        ) : (
          <div className="overflow-x-auto rounded-lg border border-border bg-surface">
            <table className="w-full min-w-[880px] text-sm">
              <thead>
                <tr className="border-b border-border text-left text-xs text-text-secondary">
                  <th className="px-4 py-2 font-medium">Agent</th>
                  <th className="px-3 py-2 font-medium">Provider</th>
                  <th className="px-3 py-2 font-medium">Model</th>
                  {showWindowColumn && <th className="px-3 py-2 font-medium">窗口</th>}
                  <th className="px-3 py-2 font-medium">额度</th>
                  <th className="px-3 py-2 font-medium">变化</th>
                  {quotaMode === "daily" && <th className="px-3 py-2 font-medium">当日请求数</th>}
                  <th className="px-4 py-2 font-medium">读取时间</th>
                </tr>
              </thead>
              <tbody>
                {quotaDisplayRows.slice(quotaHistoryPage * QUOTA_PAGE_SIZE, quotaHistoryPage * QUOTA_PAGE_SIZE + QUOTA_PAGE_SIZE).map((quota) => (
                  <tr key={quota.rowKey} className="border-b border-border last:border-0">
                    <td className="px-4 py-2 text-xs">{quota.agent}</td>
                    <td className="px-3 py-2">
                      {displayProvider(
                        accountProviders.get(quota.account_id) ??
                          accountNames.get(quota.account_id) ??
                          quota.account_id
                      )}
                    </td>
                    <td className="max-w-44 truncate px-3 py-2 text-xs" title={quota.model}>
                      {quota.model}
                    </td>
                    {showWindowColumn && (
                      <td className="px-3 py-2 text-text-secondary">{formatQuotaWindow(quota.window_name)}</td>
                    )}
                    <td className="px-3 py-2 tabular-nums" title={quotaDisplay(quota).detail}>
                      {quota.window_name.startsWith("balance")
                        ? `${quota.remaining.toFixed(2)} ${quota.unit}`
                        : quotaDisplay(quota).value}
                    </td>
                    <td className="px-3 py-2 tabular-nums text-xs text-text-secondary">
                      {quota.delta == null
                        ? "—"
                        : `${Math.abs(quota.delta).toFixed(2)} ${quota.unit}`}
                    </td>
                    {quotaMode === "daily" && (
                      <td className="px-3 py-2 tabular-nums text-xs text-text-secondary">
                        {quota.requests}
                      </td>
                    )}
                    <td className="px-4 py-2 text-xs text-text-secondary">
                      {formatReadAt(quota.read_at)}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
            <div className="flex items-center justify-between border-t border-border px-4 py-2 text-xs text-text-secondary">
              <button type="button" onClick={() => setQuotaHistoryPage((page) => Math.max(0, page - 1))} disabled={quotaHistoryPage === 0} className="rounded border border-border px-2 py-1 disabled:opacity-40">上一页</button>
              <span>第 {quotaHistoryPage + 1} / {Math.max(1, Math.ceil(quotaDisplayRows.length / QUOTA_PAGE_SIZE))} 页 · 共 {quotaDisplayRows.length} 条</span>
              <button type="button" onClick={() => setQuotaHistoryPage((page) => Math.min(Math.max(0, Math.ceil(quotaDisplayRows.length / QUOTA_PAGE_SIZE) - 1), page + 1))} disabled={quotaHistoryPage + 1 >= Math.ceil(quotaDisplayRows.length / QUOTA_PAGE_SIZE)} className="rounded border border-border px-2 py-1 disabled:opacity-40">下一页</button>
            </div>
          </div>
        )}
      </div>

    </section>
  );
}
