"use client";

import Link from "next/link";
import { useEffect, useRef, useState } from "react";

import {
  acknowledgeUsageAlert,
  checkUsageAlerts,
  fetchUsageSummary,
  getAlertSettings,
  listUsageAlerts,
  updateAlertSettings,
  listProviderAccounts,
  listQuotaHistory,
  listUsageRequests,
  fetchUsageReport,
  listQuotaSnapshots,
  refreshProviderQuotas,
  downloadUsageCsv,
  type AlertSettings,
  type ProviderAccount,
  type QuotaSnapshot,
  type UsageAlert,
  type UsageReport,
  type UsageRequestPage,
  type UsageSummary,
} from "@/lib/model-control-api";
import {
  fetchGatewayUsage,
  type GatewayUsageSummary,
} from "@/lib/gateway-api";
import {
  getAppSettings,
  updateAppSettings,
  type AppSettings,
} from "@/lib/settings-api";
import { localDateKey, usageRange, visibleInputTokens } from "@/lib/usage-range";
import { REQUEST_COLUMNS } from "@/lib/usage-columns";
import { allowanceValue } from "@/lib/allowance";
import { ContextPanel } from "@/components/usage/ContextPanel";
import { SessionsPanel } from "@/components/usage/SessionsPanel";
import {
  ManagementPageHeader,
  MetricCard,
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

export default function UsagePage() {
  const [controlUsage, setControlUsage] = useState<UsageSummary | null>(null);
  const [gatewayUsage, setGatewayUsage] = useState<GatewayUsageSummary | null>(null);
  const [quotas, setQuotas] = useState<QuotaSnapshot[]>([]);
  const [quotaHistory, setQuotaHistory] = useState<QuotaSnapshot[]>([]);
  const [quotaHistoryPage, setQuotaHistoryPage] = useState(0);
  const [accounts, setAccounts] = useState<ProviderAccount[]>([]);
  const [alertSettings, setAlertSettings] = useState<AlertSettings | null>(null);
  const [alerts, setAlerts] = useState<UsageAlert[]>([]);
  const [alertBusy, setAlertBusy] = useState(false);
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
  const [tableScale, setTableScale] = useState(1);
  const tableWrapRef = useRef<HTMLDivElement | null>(null);
  const [customStart, setCustomStart] = useState("");
  const [customEnd, setCustomEnd] = useState("");
  const [requestOffset, setRequestOffset] = useState(0);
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
    const element = tableWrapRef.current;
    if (!element) return;
    const updateScale = () => {
      const width = element.clientWidth;
      if (width > 0) setTableScale(Math.min(1, width / 1680));
    };
    updateScale();
    const observer = new ResizeObserver(updateScale);
    observer.observe(element);
    return () => observer.disconnect();
  }, []);

  useEffect(() => {
    getAppSettings()
      .then(setSettings)
      .catch(() => undefined);
  }, []);

  useEffect(() => {
    if (usageTab !== "overview") return;
    Promise.allSettled([
      fetchUsageSummary(),
      fetchGatewayUsage(),
      listQuotaSnapshots(),
      listProviderAccounts(),
      listQuotaHistory({ limit: 50 }),
      getAlertSettings(),
      listUsageAlerts(50),
    ]).then(
      ([
        control,
        gateway,
        nextQuotas,
        nextAccounts,
        nextHistory,
        nextAlertSettings,
        nextAlerts,
      ]) => {
      if (control.status === "fulfilled") setControlUsage(control.value);
      if (gateway.status === "fulfilled") setGatewayUsage(gateway.value);
      if (nextQuotas.status === "fulfilled") setQuotas(nextQuotas.value);
      if (nextAccounts.status === "fulfilled") setAccounts(nextAccounts.value);
      if (nextHistory.status === "fulfilled") setQuotaHistory(nextHistory.value);
      if (nextAlertSettings.status === "fulfilled") {
        setAlertSettings(nextAlertSettings.value);
      }
      if (nextAlerts.status === "fulfilled") setAlerts(nextAlerts.value);
      if (control.status === "rejected" && gateway.status === "rejected") {
        setError("无法加载用量数据");
        window.setTimeout(() => setUsageTick((value) => value + 1), 3000);
      } else {
        setError(null);
      }
    }
    );
  }, [usageTick, refreshTick, usageTab]);

  const patchQuotaSettings = (patch: Partial<AppSettings>) => {
    setSettings((current) => (current ? { ...current, ...patch } : current));
    void updateAppSettings(patch).catch(() => undefined);
  };

  const handleQuotaRefresh = async () => {
    setQuotaBusy(true);
    try {
      await refreshProviderQuotas();
      const [nextQuotas, nextHistory] = await Promise.all([
        listQuotaSnapshots(),
        listQuotaHistory({ limit: 50 }),
      ]);
      setQuotas(nextQuotas);
      setQuotaHistory(nextHistory);
      setError(null);
    } catch (err) {
      setError(err instanceof Error ? err.message : "刷新配额失败");
    } finally {
      setQuotaBusy(false);
    }
  };

  const handleCheckAlerts = async () => {
    setAlertBusy(true);
    setError(null);
    try {
      const result = await checkUsageAlerts();
      setAlerts(result.alerts);
    } catch (err) {
      setError(err instanceof Error ? err.message : "检查告警失败");
    } finally {
      setAlertBusy(false);
    }
  };

  const handleAckAlert = async (alertId: string) => {
    await acknowledgeUsageAlert(alertId);
    setAlerts((current) =>
      current.map((item) =>
        item.id === alertId
          ? { ...item, acknowledged_at: new Date().toISOString() }
          : item
      )
    );
  };

  const handleSaveAlert = async () => {
    if (!alertSettings) return;
    setAlertBusy(true);
    setError(null);
    try {
      setAlertSettings(
        await updateAlertSettings({
          enabled: alertSettings.enabled,
          daily_cost: alertSettings.daily_cost ?? undefined,
          daily_tokens: alertSettings.daily_tokens ?? undefined,
          quota_percent: alertSettings.quota_percent ?? undefined,
          webhook_url: alertSettings.webhook_url ?? undefined,
          channels_json: alertSettings.channels_json || "{}",
          reset_reminder: Boolean(alertSettings.reset_reminder),
          task_done_reminder: Boolean(alertSettings.task_done_reminder),
        })
      );
    } catch (err) {
      setError(err instanceof Error ? err.message : "保存告警设置失败");
    } finally {
      setAlertBusy(false);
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
  };
  const accountNames = new Map(accounts.map((account) => [account.id, account.name]));
  const formatMoney = (value: number) =>
    `${usage?.currency ?? "USD"} ${value.toFixed(4)}`;
  const quotaDisplay = (quota: QuotaSnapshot) =>
    allowanceValue(quota, settings?.allowance_display === "left" ? "left" : "used");
  const formatNumber = (value: number) =>
    new Intl.NumberFormat(settings?.language === "zh" && settings?.number_units === "chinese" ? "zh-CN" : "en-US", {
      notation: "compact",
    }).format(value);

  useEffect(() => {
    const range = periodRange(requestPeriod, customStart, customEnd, dayStart);
    const options = {
      start: range.start,
      end: range.end,
      status: requestStatus || undefined,
      agent: requestAgent || undefined,
      model: requestModel || undefined,
    };
    let retried = false;
    const retry = () => {
      if (retried) return;
      retried = true;
      window.setTimeout(() => setRequestTick((value) => value + 1), 3000);
    };
    listUsageRequests({ ...options, limit: 100, offset: requestOffset })
      .then(setRequestPage)
      .catch(retry);
    fetchUsageReport(options)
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
  }, [requestPeriod, customStart, customEnd, dayStart, requestStatus, requestAgent, requestModel, requestOffset, requestTick, refreshTick, usageTab]);

  const requestRows = requestPage?.requests ?? [];
  const requestSummary = report?.summary ?? requestPage?.summary;
  const seriesRows = report?.hourly_series ?? [];
  const seriesGroup = (row: (typeof seriesRows)[number]) =>
    splitBy === "provider"
      ? row.provider ?? "未指定供应商"
      : splitBy === "agent"
        ? row.client_name ?? "未指定 Agent"
        : splitBy === "model_provider"
          ? `${row.model_resolved ?? "未指定模型"} · ${row.provider ?? "未指定供应商"}`
          : row.model_resolved ?? "未指定模型";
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
  const chartColors = ["#5b5bd6", "#0ea5e9", "#10b981", "#f59e0b", "#ef4444", "#a855f7"];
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
      <ManagementPageHeader
        title="用量"
        description="统计 Gateway 调用与 Codex / Claude / Pi 会话日志；运行 trace 只用于执行诊断，不作为账单。"
        actions={
          <>
            <button type="button" onClick={() => setRefreshTick((value) => value + 1)} className="rounded-lg border border-border px-3 py-1.5 text-sm hover:bg-sidebar">刷新</button>
            <select value={refreshSeconds} onChange={(event) => setRefreshSeconds(Number(event.target.value))} className="rounded-lg border border-border bg-surface px-2 py-1.5 text-sm" title="刷新周期">
              <option value={5}>5 秒</option><option value={10}>10 秒</option><option value={30}>30 秒</option><option value={60}>1 分钟</option><option value={300}>5 分钟</option><option value={900}>15 分钟</option><option value={1800}>30 分钟</option><option value={0}>关闭</option>
            </select>
            <Link
              href="/runs"
              className="rounded-lg border border-border px-3 py-1.5 text-sm hover:bg-sidebar"
            >
              全部运行记录
            </Link>
          </>
        }
      />

      <div className="mb-5 flex flex-wrap gap-1 rounded-lg border border-border bg-surface p-1">
        {([
          ["overview", "概览"],
          ["requests", "请求"],
          ["sessions", "会话"],
          ["context", "上下文"],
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

      <div className={`mb-5 grid gap-2 sm:grid-cols-2 xl:grid-cols-4 ${usageTab === "overview" ? "" : "hidden"}`}>
        <MetricCard
          label="总请求"
          value={usage?.requests ?? 0}
          detail={`${usage?.clients.length ?? 0} 个客户端`}
        />
        <MetricCard
          label="Gateway Token"
          value={formatNumber(usage?.total_tokens ?? 0)}
          detail={`${formatNumber(usage?.input_tokens ?? 0)} 输入 / ${formatNumber(usage?.output_tokens ?? 0)} 输出 · 缓存 ${formatNumber(usage?.cached_tokens ?? 0)} · 推理 ${formatNumber(usage?.reasoning_tokens ?? 0)}`}
        />
        <MetricCard
          label="Provider 数量"
          value={usage?.providers.length ?? 0}
          detail={usage?.providers.map((item) => item.provider).join(" · ") || "还没有 Provider 调用"}
        />
        <MetricCard
          label="估算成本"
          value={formatMoney(usage?.cost_usd ?? 0)}
          detail="按 Gateway 账本统计"
        />
      </div>

      {error && usageTab === "overview" && <p className="mb-3 text-sm text-red-500">{error}</p>}

      <div className={usageTab === "requests" ? "" : "hidden"}>
        <div className="mb-3 flex flex-wrap items-center gap-2">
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
          {(["", "failed", "retry_success"] as const).map((status) => (
            <button key={status || "all"} type="button" onClick={() => { setRequestStatus(status); setRequestOffset(0); }} className={`rounded-lg border px-2.5 py-1 text-xs ${requestStatus === status ? "border-accent text-accent" : "border-border text-text-secondary hover:bg-sidebar"}`}>
              {status === "" ? "全部" : status === "failed" ? "失败" : "重试后成功"}
            </button>
          ))}
          <span className="mx-1 h-4 w-px bg-border" />
          <select value={requestAgent} onChange={(event) => { setRequestAgent(event.target.value); setRequestOffset(0); }} className="rounded-lg border border-border bg-surface px-2 py-1 text-xs">
            <option value="">全部 Agent</option>
            {(report?.filters?.agents ?? []).map((item) => <option key={item} value={item}>{item}</option>)}
          </select>
          <select value={requestModel} onChange={(event) => { setRequestModel(event.target.value); setRequestOffset(0); }} className="rounded-lg border border-border bg-surface px-2 py-1 text-xs">
            <option value="">全部模型</option>
            {(report?.filters?.models ?? []).map((item) => <option key={item} value={item}>{item}</option>)}
          </select>
          <span className="flex-1" />
          <button type="button" onClick={() => void downloadUsageCsv(csvOptions).catch((reason) => setError(reason instanceof Error ? reason.message : "导出失败"))} className="rounded-lg border border-border px-3 py-1.5 text-xs hover:bg-sidebar">导出 CSV</button>
        </div>

        <p className="mb-2 text-xs text-text-secondary">统计网关调用与会话日志调用；被拒绝的请求计入请求数，但不计费。</p>
        <div className="mb-3 grid overflow-hidden rounded-lg border border-border bg-surface sm:grid-cols-2 xl:grid-cols-5">
          <div className="px-4 py-4">
            <p className="text-xs text-text-secondary">Token</p>
            <p className="mt-1 text-3xl font-semibold tabular-nums">{formatNumber(requestSummary?.total_tokens ?? 0)}</p>
            <p className="mt-1 text-xs text-text-secondary">{uncachedOnly ? "未缓存输入" : "输入"} {formatNumber(inputTokens(requestSummary?.input_tokens ?? 0, requestSummary?.cached_tokens ?? 0))} · 输出 {formatNumber(requestSummary?.output_tokens ?? 0)} · 缓存 {formatNumber(requestSummary?.cached_tokens ?? 0)}</p>
          </div>
          <div className="border-t border-border px-4 py-4 sm:border-l sm:border-t-0">
            <p className="text-xs text-text-secondary">请求</p>
            <p className="mt-1 text-3xl font-semibold tabular-nums">{requestSummary?.requests ?? 0}</p>
            <p className="mt-1 text-xs text-text-secondary">{requestSummary?.requests ? "全部请求" : "没有失败"}</p>
          </div>
          <div className="border-t border-border px-4 py-4 sm:border-l sm:border-t-0">
            <p className="text-xs text-text-secondary">费用</p>
            <p className="mt-1 text-3xl font-semibold tabular-nums text-emerald-600">{formatMoney(requestSummary?.cost_usd ?? 0)}</p>
            <p className="mt-1 text-xs text-text-secondary">{(requestSummary?.unpriced_requests ?? 0) > 0 ? `按模型价格估算 · ${requestSummary?.unpriced_requests} 条未计价` : "按模型价格估算"}</p>
          </div>
          <div className="border-t border-border px-4 py-4 sm:border-l sm:border-t-0">
            <p className="text-xs text-text-secondary">缓存命中率</p>
            <p className="mt-1 text-3xl font-semibold tabular-nums">{(requestSummary?.cache_hit_rate ?? 0).toFixed(1)}%</p>
            <div className="mt-2 h-1.5 overflow-hidden rounded-full bg-border">
              <div className="h-full rounded-full bg-emerald-500" style={{ width: `${Math.min(100, requestSummary?.cache_hit_rate ?? 0)}%` }} />
            </div>
          </div>
          <div className="border-t border-border px-4 py-4 sm:border-l sm:border-t-0">
            <p className="text-xs text-text-secondary">输出速度</p>
            <p className="mt-1 text-3xl font-semibold tabular-nums">{requestSummary && requestSummary.duration_ms > 0 ? `${((requestSummary.timed_output_tokens ?? 0) / (requestSummary.duration_ms / 1000)).toFixed(1)}` : "—"}</p>
            <p className="mt-1 text-xs text-text-secondary">{requestSummary && requestSummary.duration_ms > 0 ? "tok/s · 按账本耗时估算" : "没有可计时的流式回复"}</p>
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

            <div className="w-full shrink-0 border-border lg:w-80 lg:border-l lg:pl-5">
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
            <div className="flex gap-1">
              {(["tokens", "requests", "cost"] as const).map((metric) => (
                <button key={metric} type="button" onClick={() => setChartMetric(metric)} className={`rounded border px-2 py-0.5 text-[10px] ${chartMetric === metric ? "border-accent text-accent" : "border-border text-text-secondary"}`}>
                  {{ tokens: "Token", requests: "请求", cost: "费用" }[metric]}
                </button>
              ))}
            </div>
          </div>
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
          <div className="rounded-lg border border-border bg-surface px-4 py-3"><p className="text-xs text-text-secondary">全部请求</p><p className="mt-1 text-xl font-semibold">{requestSummary?.requests ?? 0}</p><p className="text-xs text-text-secondary">{formatNumber((requestSummary?.input_tokens ?? 0) + (requestSummary?.output_tokens ?? 0))} token</p></div>
          <div className="rounded-lg border border-border bg-surface px-4 py-3"><p className="text-xs text-text-secondary">经过 Gateway</p><p className="mt-1 text-xl font-semibold">{requestSummary?.gateway_requests ?? 0}</p><p className="text-xs text-text-secondary">OpenTalos 账本</p></div>
          <div className="rounded-lg border border-border bg-surface px-4 py-3"><p className="text-xs text-text-secondary">不经过 Gateway</p><p className="mt-1 text-xl font-semibold">{requestSummary?.session_requests ?? 0}</p><p className="text-xs text-text-secondary">Codex / Claude / Pi 会话日志</p></div>
        </div>

        <div className="mb-3 grid gap-2 lg:grid-cols-2">
        <div>
          <h2 className="mb-2 text-sm font-medium">调用记录 · Provider 账号</h2>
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
                    {account.provider}/{account.account_name}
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

        <div>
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
                  <span className="truncate">{client.client_name}</span>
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


        <div className="mb-2 flex flex-wrap items-center justify-between gap-2">
          <p className="text-xs text-text-secondary">推理强度「默认」表示请求没有指定；首字耗时「未记录」表示会话日志不含该字段；非流式请求显示「非流式」。</p>
          <span className="text-[10px] text-text-secondary">表格自动缩放 {Math.round(tableScale * 100)}%</span>
        </div>
        <div ref={tableWrapRef} className="overflow-hidden rounded-lg border border-border bg-surface">
          <table className="w-full min-w-[1680px] text-xs" style={{ zoom: tableScale }}>
            <thead>
              <tr className="border-b border-border text-left text-text-secondary">
                {REQUEST_COLUMNS.map((column) => (
                  <th key={column.key} className="px-3 py-2 font-medium">
                    {column.label}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {requestRows.map((request) => {
                const hit = request.cached_tokens && request.input_tokens + request.cached_tokens > 0
                  ? (request.cached_tokens / (request.input_tokens + request.cached_tokens)) * 100
                  : 0;
                // Output speed is only defined for gateway calls (log rows lack timing).
                const speed =
                  request.source === "gateway" && request.duration_ms
                    ? request.output_tokens / (request.duration_ms / 1000)
                    : 0;
                return (
                  <tr key={request.id} className="border-b border-border last:border-0">
                    <td className="px-3 py-2 font-mono text-[10px] text-text-secondary">{request.created_at.slice(11, 19)}</td>
                    <td className="px-3 py-2">{request.client_name ?? request.client ?? "—"}</td>
                    <td className="px-3 py-2 font-mono">{request.model_requested}</td>
                    <td className="px-3 py-2">{request.provider ?? "—"} · {request.account_name ?? "—"}</td>
                    <td className="px-3 py-2 font-mono">{request.model_resolved ?? "—"}</td>
                    <td
                      className="px-3 py-2"
                      title={request.reasoning_effort ? `请求指定：${request.reasoning_effort}` : request.source === "session" ? "会话日志没有记录推理强度；按模型默认值显示" : "请求没有设置推理强度；按模型默认值显示"}
                    >
                      {request.reasoning_effort ?? "默认"}
                    </td>
                    <td className="px-3 py-2 tabular-nums">{formatNumber(inputTokens(request.input_tokens, request.cached_tokens ?? 0))}</td>
                    <td className="px-3 py-2 tabular-nums">{formatNumber(request.output_tokens)}</td>
                    <td className="px-3 py-2 tabular-nums" title="0 表示本次请求没有写入缓存">{formatNumber(request.cache_write_tokens ?? 0)}</td>
                    <td className="px-3 py-2 tabular-nums">{formatNumber(request.cached_tokens ?? 0)}</td>
                    <td className="px-3 py-2 tabular-nums">{hit.toFixed(2)}%</td>
                    <td className="px-3 py-2 tabular-nums">{request.unpriced || request.cost_usd === null ? <span className="text-amber-600">未计价</span> : `${request.cost_currency ?? "USD"} ${request.cost_usd > 0 && request.cost_usd < 0.0001 ? request.cost_usd.toExponential(2) : request.cost_usd.toFixed(4)}`}</td>
                    <td
                      className="px-3 py-2 tabular-nums"
                      title={request.ttft_ms != null ? "从发起请求到收到第一个响应片段" : request.stream ? (request.source === "session" ? "会话日志不记录首字耗时" : "该请求没有记录首字耗时（旧账本或上游未提供）") : "非流式请求没有首字耗时"}
                    >
                      {request.ttft_ms != null ? `${request.ttft_ms} ms` : request.stream ? "未记录" : "非流式"}
                    </td>
                    <td className="px-3 py-2 tabular-nums">{request.duration_ms ? `${(request.duration_ms / 1000).toFixed(1)}s` : "—"}</td>
                    <td className="px-3 py-2 tabular-nums">{speed ? `${speed.toFixed(1)} tok/s` : "—"}</td>
                    <td className="px-3 py-2"><span className={request.status === "ok" ? "text-emerald-600" : "text-red-500"}>{request.status === "ok" ? "成功" : request.status}</span></td>
                  </tr>
                );
              })}
            </tbody>
          </table>
          {requestRows.length === 0 && (
            <p className="px-4 py-8 text-sm text-text-secondary">
              当前筛选没有匹配的请求。可放宽时间范围，或清除状态 / Agent / 模型筛选。
            </p>
          )}
          <div className="flex items-center justify-between border-t border-border px-4 py-2 text-xs text-text-secondary">
            <button type="button" onClick={() => setRequestOffset(Math.max(0, requestOffset - 100))} disabled={requestOffset === 0} className="rounded border border-border px-2 py-1 disabled:opacity-40">较新</button>
            <span>第 {requestOffset + 1}-{Math.min(requestOffset + 100, requestPage?.total ?? 0)} 条，共 {requestPage?.total ?? 0} 条</span>
            <button type="button" onClick={() => setRequestOffset(requestOffset + 100)} disabled={(requestPage?.total ?? 0) <= requestOffset + 100} className="rounded border border-border px-2 py-1 disabled:opacity-40">较早</button>
          </div>
        </div>
      </div>

      <div className={usageTab === "overview" ? "mt-6" : "hidden"}>
        <div className="mb-2 flex flex-wrap items-center justify-between gap-2">
          <h2 className="text-sm font-medium">配额余额</h2>
          <div className="flex flex-wrap items-center gap-2 text-xs text-text-secondary">
            <label className="flex items-center gap-1">
              自动刷新
              <select
                value={settings?.quota_refresh_mode ?? "manual"}
                onChange={(event) =>
                  patchQuotaSettings({
                    quota_refresh_mode: event.target.value as AppSettings["quota_refresh_mode"],
                  })
                }
                className="rounded-md border border-border bg-surface px-1.5 py-0.5"
              >
                <option value="auto">自动</option>
                <option value="manual">仅手动</option>
              </select>
            </label>
            {settings?.quota_refresh_mode === "auto" && (
              <label className="flex items-center gap-1">
                间隔（分钟）
                <input
                  type="number"
                  min={1}
                  max={1440}
                  value={settings.quota_refresh_minutes}
                  onChange={(event) =>
                    patchQuotaSettings({
                      quota_refresh_minutes: Number(event.target.value) || 30,
                    })
                  }
                  className="w-16 rounded-md border border-border bg-surface px-1.5 py-0.5"
                />
              </label>
            )}
            <button
              type="button"
              onClick={() => void handleQuotaRefresh()}
              disabled={quotaBusy}
              className="rounded-md border border-border px-2 py-1 hover:bg-sidebar disabled:opacity-50"
            >
              {quotaBusy ? "刷新中…" : "立即刷新"}
            </button>
          </div>
        </div>
        {quotas.length === 0 ? (
          <p className="text-sm text-text-secondary">还没有配额快照。</p>
        ) : (
          <div className="overflow-x-auto rounded-lg border border-border bg-surface">
            <table className="w-full min-w-[620px] text-sm">
              <thead>
                <tr className="border-b border-border text-left text-xs text-text-secondary">
                  <th className="px-4 py-2 font-medium">账号</th>
                  <th className="px-3 py-2 font-medium">窗口</th>
                  <th className="px-3 py-2 font-medium">额度</th>
                  <th className="px-3 py-2 font-medium">重置时间</th>
                  <th className="px-4 py-2 font-medium">读取时间</th>
                </tr>
              </thead>
              <tbody>
                {quotas.map((quota) => (
                  <tr key={quota.id} className="border-b border-border last:border-0">
                    <td className="px-4 py-2">
                      {accountNames.get(quota.account_id) ?? quota.account_id}
                    </td>
                    <td className="px-3 py-2 text-text-secondary">{quota.window_name}</td>
                    <td className="px-3 py-2 tabular-nums" title={quotaDisplay(quota).detail}>
                      {quotaDisplay(quota).value}
                    </td>
                    <td className="px-3 py-2 font-mono text-xs text-text-secondary">
                      {quota.reset_at ?? "—"}
                    </td>
                    <td className="px-4 py-2 font-mono text-xs text-text-secondary">
                      {quota.read_at}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>

      <div className={usageTab === "context" ? "" : "hidden"}>
        <ContextPanel refreshTick={refreshTick} active={usageTab === "context"} dayStart={dayStart} />
      </div>

      <div className={usageTab === "sessions" ? "" : "hidden"}>
        <SessionsPanel refreshTick={refreshTick} active={usageTab === "sessions"} dayStart={dayStart} />
      </div>

      <div className={usageTab === "overview" ? "mt-6" : "hidden"}>
        <h2 className="mb-2 text-sm font-medium">配额历史</h2>
        {quotaHistory.length === 0 ? (
          <p className="text-sm text-text-secondary">还没有历史快照。</p>
        ) : (
          <div className="overflow-x-auto rounded-lg border border-border bg-surface">
            <table className="w-full min-w-[620px] text-sm">
              <thead>
                <tr className="border-b border-border text-left text-xs text-text-secondary">
                  <th className="px-4 py-2 font-medium">账号</th>
                  <th className="px-3 py-2 font-medium">窗口</th>
                  <th className="px-3 py-2 font-medium">额度</th>
                  <th className="px-4 py-2 font-medium">读取时间</th>
                </tr>
              </thead>
              <tbody>
                {quotaHistory.slice(quotaHistoryPage * 5, quotaHistoryPage * 5 + 5).map((quota) => (
                  <tr key={quota.id} className="border-b border-border last:border-0">
                    <td className="px-4 py-2">
                      {accountNames.get(quota.account_id) ?? quota.account_id}
                    </td>
                    <td className="px-3 py-2 text-text-secondary">{quota.window_name}</td>
                    <td className="px-3 py-2 tabular-nums" title={quotaDisplay(quota).detail}>
                      {quotaDisplay(quota).value}
                    </td>
                    <td className="px-4 py-2 font-mono text-xs text-text-secondary">
                      {quota.read_at}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
            <div className="flex items-center justify-between border-t border-border px-4 py-2 text-xs text-text-secondary">
              <button type="button" onClick={() => setQuotaHistoryPage((page) => Math.max(0, page - 1))} disabled={quotaHistoryPage === 0} className="rounded border border-border px-2 py-1 disabled:opacity-40">上一页</button>
              <span>第 {quotaHistoryPage + 1} / {Math.max(1, Math.ceil(quotaHistory.length / 5))} 页</span>
              <button type="button" onClick={() => setQuotaHistoryPage((page) => Math.min(Math.max(0, Math.ceil(quotaHistory.length / 5) - 1), page + 1))} disabled={quotaHistoryPage + 1 >= Math.ceil(quotaHistory.length / 5)} className="rounded border border-border px-2 py-1 disabled:opacity-40">下一页</button>
            </div>
          </div>
        )}
      </div>

      <div className={usageTab === "overview" ? "mt-6 border-t border-border pt-5" : "hidden"}>
        <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
          <h2 className="text-sm font-medium">用量告警</h2>
          <div className="flex gap-2">
            <button
              type="button"
              onClick={() => void handleSaveAlert()}
              disabled={alertBusy || !alertSettings}
              className="rounded-lg border border-border px-3 py-1.5 text-sm hover:bg-sidebar disabled:opacity-50"
            >
              保存设置
            </button>
            <button
              type="button"
              onClick={() => void handleCheckAlerts()}
              disabled={alertBusy}
              className="rounded-lg border border-border px-3 py-1.5 text-sm hover:bg-sidebar disabled:opacity-50"
            >
              立即检查
            </button>
          </div>
        </div>
        {alertSettings && (
          <div className="grid gap-2 text-sm md:grid-cols-5">
            <label className="flex items-center gap-2 rounded-lg border border-border px-3 py-1.5">
              <input
                type="checkbox"
                checked={alertSettings.enabled}
                onChange={(event) =>
                  setAlertSettings({ ...alertSettings, enabled: event.target.checked })
                }
              />
              启用
            </label>
            <input
              value={alertSettings.daily_cost ?? ""}
              onChange={(event) =>
                setAlertSettings({
                  ...alertSettings,
                  daily_cost: event.target.value ? Number(event.target.value) : null,
                })
              }
              type="number"
              min="0"
              step="0.01"
              placeholder="每日成本阈值"
              className="rounded-lg border border-border px-3 py-1.5"
            />
            <input
              value={alertSettings.daily_tokens ?? ""}
              onChange={(event) =>
                setAlertSettings({
                  ...alertSettings,
                  daily_tokens: event.target.value ? Number(event.target.value) : null,
                })
              }
              type="number"
              min="0"
              placeholder="每日 token 阈值"
              className="rounded-lg border border-border px-3 py-1.5"
            />
            <input
              value={alertSettings.quota_percent ?? ""}
              onChange={(event) =>
                setAlertSettings({
                  ...alertSettings,
                  quota_percent: event.target.value ? Number(event.target.value) : null,
                })
              }
              type="number"
              min="0"
              max="100"
              placeholder="剩余配额 % 阈值"
              className="rounded-lg border border-border px-3 py-1.5"
            />
            <input
              value={alertSettings.webhook_url ?? ""}
              onChange={(event) =>
                setAlertSettings({ ...alertSettings, webhook_url: event.target.value })
              }
              placeholder="Webhook URL（可选）"
              className="rounded-lg border border-border px-3 py-1.5"
            />
            <textarea
              value={alertSettings.channels_json || "{}"}
              onChange={(event) =>
                setAlertSettings({ ...alertSettings, channels_json: event.target.value })
              }
              placeholder='通知通道 JSON：bark_url、telegram_bot_token、discord_webhook、pushover_token、dingtalk_webhook、serverchan_key'
              rows={2}
              className="rounded-lg border border-border px-3 py-1.5 font-mono text-xs md:col-span-5"
            />
            <label className="flex items-center gap-2 text-xs text-text-secondary">
              <input
                type="checkbox"
                checked={Boolean(alertSettings.reset_reminder)}
                onChange={(event) =>
                  setAlertSettings({ ...alertSettings, reset_reminder: event.target.checked })
                }
              />
              配额重置提醒
            </label>
            <label className="flex items-center gap-2 text-xs text-text-secondary">
              <input
                type="checkbox"
                checked={Boolean(alertSettings.task_done_reminder)}
                onChange={(event) =>
                  setAlertSettings({ ...alertSettings, task_done_reminder: event.target.checked })
                }
              />
              任务完成提醒
            </label>
          </div>
        )}
        <div className="mt-3 divide-y divide-border rounded-lg border border-border bg-surface">
          {alerts.length === 0 ? (
            <p className="px-4 py-6 text-sm text-text-secondary">还没有告警。</p>
          ) : (
            alerts.map((alert) => (
              <div
                key={alert.id}
                className="flex flex-wrap items-center gap-2 px-4 py-2 text-sm"
              >
                <span
                  className={
                    alert.severity === "critical" ? "text-red-500" : "text-amber-500"
                  }
                >
                  {alert.severity === "critical" ? "严重" : "警告"}
                </span>
                <span className="min-w-0 flex-1">{alert.message}</span>
                <span className="font-mono text-xs text-text-secondary">
                  {alert.created_at}
                </span>
                {alert.acknowledged_at ? (
                  <span className="text-xs text-text-secondary">已确认</span>
                ) : (
                  <button
                    type="button"
                    onClick={() => void handleAckAlert(alert.id)}
                    className="rounded border border-border px-2 py-1 text-xs hover:bg-sidebar"
                  >
                    确认
                  </button>
                )}
              </div>
            ))
          )}
        </div>
      </div>
    </section>
  );
}
