"use client";

import Link from "next/link";
import { useEffect, useState } from "react";

import {
  acknowledgeUsageAlert,
  checkUsageAlerts,
  fetchUsageSummary,
  getAlertSettings,
  listUsageAlerts,
  updateAlertSettings,
  listProviderAccounts,
  listQuotaHistory,
  listQuotaSnapshots,
  usageCsvUrl,
  type AlertSettings,
  type ProviderAccount,
  type QuotaSnapshot,
  type UsageAlert,
  type UsageSummary,
} from "@/lib/model-control-api";
import {
  fetchGatewayUsage,
  listGatewayRequests,
  type GatewayRequest,
  type GatewayUsageSummary,
} from "@/lib/gateway-api";
import { getAppSettings, type AppSettings } from "@/lib/settings-api";
import {
  listSessionRequests,
  listSessions,
  type AgentSession,
  type GatewayRequestRow,
} from "@/lib/session-api";
import {
  ManagementPageHeader,
  MetricCard,
} from "@/components/ui/ManagementPage";

export default function UsagePage() {
  const [controlUsage, setControlUsage] = useState<UsageSummary | null>(null);
  const [gatewayUsage, setGatewayUsage] = useState<GatewayUsageSummary | null>(null);
  const [quotas, setQuotas] = useState<QuotaSnapshot[]>([]);
  const [quotaHistory, setQuotaHistory] = useState<QuotaSnapshot[]>([]);
  const [accounts, setAccounts] = useState<ProviderAccount[]>([]);
  const [alertSettings, setAlertSettings] = useState<AlertSettings | null>(null);
  const [alerts, setAlerts] = useState<UsageAlert[]>([]);
  const [alertBusy, setAlertBusy] = useState(false);
  const [sessions, setSessions] = useState<AgentSession[]>([]);
  const [requests, setRequests] = useState<GatewayRequest[]>([]);
  const [usageTab, setUsageTab] = useState<"overview" | "requests" | "sessions" | "context">("overview");
  const [requestQuery, setRequestQuery] = useState("");
  const [requestStatus, setRequestStatus] = useState("");
  const [expandedSession, setExpandedSession] = useState<string | null>(null);
  const [sessionRequests, setSessionRequests] = useState<GatewayRequestRow[]>([]);
  const [settings, setSettings] = useState<AppSettings | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    Promise.allSettled([
      fetchUsageSummary(),
      fetchGatewayUsage(),
      listQuotaSnapshots(),
      listProviderAccounts(),
      listQuotaHistory({ limit: 50 }),
      getAlertSettings(),
      listUsageAlerts(50),
      getAppSettings(),
    ]).then(
      ([
        control,
        gateway,
        nextQuotas,
        nextAccounts,
        nextHistory,
        nextAlertSettings,
        nextAlerts,
        nextSettings,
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
      if (nextSettings.status === "fulfilled") setSettings(nextSettings.value);
      if (control.status === "rejected" && gateway.status === "rejected") {
        setError("无法加载用量数据");
      }
    }
    );
  }, []);

  useEffect(() => {
    listSessions({ limit: 50 })
      .then(setSessions)
      .catch(() => setSessions([]));
    listGatewayRequests(200)
      .then(setRequests)
      .catch(() => setRequests([]));
  }, []);

  const showSessionRequests = async (sessionId: string) => {
    if (expandedSession === sessionId) {
      setExpandedSession(null);
      return;
    }
    setExpandedSession(sessionId);
    setSessionRequests([]);
    try {
      setSessionRequests(await listSessionRequests(sessionId));
    } catch {
      setSessionRequests([]);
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
  const accountNames = new Map(accounts.map((account) => [account.id, account.name]));
  const formatMoney = (value: number) =>
    `${usage?.currency ?? "USD"} ${value.toFixed(4)}`;
  const formatNumber = (value: number) =>
    new Intl.NumberFormat(settings?.number_units === "chinese" ? "zh-CN" : "en-US", {
      notation: "compact",
    }).format(value);

  const filteredRequests = requests.filter((request) => {
    const needle = requestQuery.trim().toLowerCase();
    const haystack = `${request.id} ${request.model_requested} ${request.model_resolved ?? ""} ${request.provider ?? ""} ${request.account_name ?? ""} ${request.client_name ?? ""}`.toLowerCase();
    return (!needle || haystack.includes(needle)) && (!requestStatus || request.status === requestStatus);
  });

  return (
    <section className="p-6">
      <ManagementPageHeader
        title="用量"
        description="查看 Gateway 账本中的 Provider 与客户端 Token/成本；运行 trace 只用于执行诊断，不作为账单。"
        actions={
          <>
            <a
              href={usageCsvUrl()}
              className="rounded-lg border border-border px-3 py-1.5 text-sm hover:bg-sidebar"
            >
              导出 CSV
            </a>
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
          label="Gateway 请求"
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

      <div className={`grid gap-6 lg:grid-cols-2 ${usageTab === "overview" ? "" : "hidden"}`}>
        <div>
          <h2 className="mb-2 text-sm font-medium">Provider 账号</h2>
          <div className="overflow-hidden rounded-lg border border-border bg-surface">
            {(usage?.accounts.length ?? 0) === 0 ? (
              <p className="px-4 py-8 text-sm text-text-secondary">还没有账号用量。</p>
            ) : (
              usage?.accounts.map((account, index) => (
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
          <h2 className="mb-2 text-sm font-medium">客户端</h2>
          <div className="overflow-hidden rounded-lg border border-border bg-surface">
            {(usage?.clients.length ?? 0) === 0 ? (
              <p className="px-4 py-8 text-sm text-text-secondary">还没有客户端调用。</p>
            ) : (
              usage?.clients.map((client, index) => (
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

      <div className={usageTab === "requests" ? "" : "hidden"}>
        <div className="mb-3 flex flex-wrap gap-2">
          <input
            value={requestQuery}
            onChange={(event) => setRequestQuery(event.target.value)}
            placeholder="搜索请求、模型、Provider、账号或客户端"
            className="min-w-0 flex-1 rounded-lg border border-border bg-surface px-3 py-1.5 text-sm"
          />
          <select
            value={requestStatus}
            onChange={(event) => setRequestStatus(event.target.value)}
            className="rounded-lg border border-border bg-surface px-3 py-1.5 text-sm"
          >
            <option value="">全部状态</option>
            <option value="ok">成功</option>
            <option value="error">失败</option>
            <option value="running">运行中</option>
          </select>
          <span className="self-center text-xs text-text-secondary">{filteredRequests.length} 条</span>
        </div>
        <div className="overflow-x-auto rounded-lg border border-border bg-surface">
          <table className="w-full min-w-[980px] text-sm">
            <thead>
              <tr className="border-b border-border text-left text-xs text-text-secondary">
                <th className="px-4 py-2 font-medium">时间</th>
                <th className="px-3 py-2 font-medium">模型</th>
                <th className="px-3 py-2 font-medium">Provider / 账号</th>
                <th className="px-3 py-2 font-medium">客户端</th>
                <th className="px-3 py-2 font-medium">状态</th>
                <th className="px-3 py-2 font-medium">Token</th>
                <th className="px-3 py-2 font-medium">成本</th>
                <th className="px-3 py-2 font-medium">耗时</th>
                <th className="px-4 py-2 font-medium">详情</th>
              </tr>
            </thead>
            <tbody>
              {filteredRequests.map((request) => (
                <tr key={request.id} className="border-b border-border last:border-0 align-top">
                  <td className="px-4 py-2 font-mono text-[11px] text-text-secondary">{request.created_at.slice(0, 19).replace("T", " ")}</td>
                  <td className="px-3 py-2">
                    <p className="font-mono text-xs">{request.model_resolved ?? request.model_requested}</p>
                    <p className="font-mono text-[10px] text-text-secondary">{request.id.slice(0, 10)}</p>
                  </td>
                  <td className="px-3 py-2 text-xs">{request.provider ?? "—"} / {request.account_name ?? "—"}</td>
                  <td className="px-3 py-2 text-xs">{request.client_name ?? request.client ?? "—"}</td>
                  <td className="px-3 py-2 text-xs">
                    <span className={request.status === "ok" ? "text-emerald-600" : request.status === "running" ? "text-sky-600" : "text-red-500"}>{request.status}</span>
                  </td>
                  <td className="px-3 py-2 text-xs tabular-nums">
                    {formatNumber(request.input_tokens)} / {formatNumber(request.output_tokens)} / {formatNumber(request.total_tokens)}
                    <p className="text-[10px] text-text-secondary">缓存 {formatNumber(request.cached_tokens ?? 0)} · 推理 {formatNumber(request.reasoning_tokens ?? 0)}</p>
                  </td>
                  <td className="px-3 py-2 text-xs tabular-nums">{request.cost_currency ?? "USD"} {request.cost_usd.toFixed(4)}</td>
                  <td className="px-3 py-2 text-xs tabular-nums">{request.duration_ms ?? "—"}ms</td>
                  <td className="px-4 py-2 text-xs">
                    <details>
                      <summary className="cursor-pointer text-accent">查看</summary>
                      <pre className="mt-1 max-w-[360px] overflow-auto rounded bg-sidebar p-2 text-[10px]">
                        {JSON.stringify({ routing: request.routing_trace, error: request.error, session_id: request.session_id, turn_id: request.turn_id, attempt: request.attempt, billable: request.billable }, null, 2)}
                      </pre>
                    </details>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
          {filteredRequests.length === 0 && <p className="px-4 py-8 text-sm text-text-secondary">没有匹配的 Gateway 请求。</p>}
        </div>
      </div>

      <div className={usageTab === "overview" ? "mt-6" : "hidden"}>
        <h2 className="mb-2 text-sm font-medium">配额余额</h2>
        {quotas.length === 0 ? (
          <p className="text-sm text-text-secondary">还没有配额快照。</p>
        ) : (
          <div className="overflow-x-auto rounded-lg border border-border bg-surface">
            <table className="w-full min-w-[620px] text-sm">
              <thead>
                <tr className="border-b border-border text-left text-xs text-text-secondary">
                  <th className="px-4 py-2 font-medium">账号</th>
                  <th className="px-3 py-2 font-medium">窗口</th>
                  <th className="px-3 py-2 font-medium">{settings?.allowance_display === "used" ? "已用" : "剩余"}</th>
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
                    <td className="px-3 py-2 tabular-nums">
                      {settings?.allowance_display === "used"
                        ? `${Math.max(0, quota.limit_value - quota.remaining)} / ${quota.limit_value} ${quota.unit}`
                        : `${quota.remaining} / ${quota.limit_value} ${quota.unit}`}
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

      <div className={usageTab === "context" ? "mt-6" : "hidden"}>
        <h2 className="mb-2 text-sm font-medium">上下文占用</h2>
        {(usage?.contexts.length ?? 0) === 0 ? (
          <p className="text-sm text-text-secondary">还没有带上下文窗口的模型调用。</p>
        ) : (
          <div className="overflow-x-auto rounded-lg border border-border bg-surface">
            <table className="w-full min-w-[680px] text-sm">
              <thead>
                <tr className="border-b border-border text-left text-xs text-text-secondary">
                  <th className="px-4 py-2 font-medium">模型</th>
                  <th className="px-3 py-2 font-medium">Provider / 账号</th>
                  <th className="px-3 py-2 font-medium">请求</th>
                  <th className="px-3 py-2 font-medium">平均输入</th>
                  <th className="px-3 py-2 font-medium">上下文窗口</th>
                  <th className="px-4 py-2 font-medium">平均占用</th>
                </tr>
              </thead>
              <tbody>
                {usage?.contexts.map((context) => (
                  <tr
                    key={`${context.model_resolved}-${context.account_name ?? ""}`}
                    className="border-b border-border last:border-0"
                  >
                    <td className="px-4 py-2 font-mono text-xs">{context.model_resolved}</td>
                    <td className="px-3 py-2 text-text-secondary">
                      {context.provider ?? "—"} / {context.account_name ?? "—"}
                    </td>
                    <td className="px-3 py-2 tabular-nums">{context.requests}</td>
                    <td className="px-3 py-2 tabular-nums">
                      {Math.round(context.avg_input_tokens)}
                    </td>
                    <td className="px-3 py-2 tabular-nums">
                      {formatNumber(context.context_window)}
                    </td>
                    <td className="px-4 py-2 tabular-nums">
                      {((context.avg_input_tokens / context.context_window) * 100).toFixed(1)}%
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>

      <div className={usageTab === "sessions" ? "mt-6" : "hidden"}>
        <h2 className="mb-2 text-sm font-medium">Session 用量</h2>
        {sessions.length === 0 ? (
          <p className="text-sm text-text-secondary">还没有 Session 记录。</p>
        ) : (
          <div className="overflow-x-auto rounded-lg border border-border bg-surface">
            <table className="w-full min-w-[760px] text-sm">
              <thead>
                <tr className="border-b border-border text-left text-xs text-text-secondary">
                  <th className="px-4 py-2 font-medium">Session</th>
                  <th className="px-3 py-2 font-medium">任务</th>
                  <th className="px-3 py-2 font-medium">状态</th>
                  <th className="px-3 py-2 font-medium">Token</th>
                  <th className="px-3 py-2 font-medium">成本</th>
                  <th className="px-4 py-2 font-medium">请求</th>
                </tr>
              </thead>
              <tbody>
                {sessions.map((item) => (
                  <tr key={item.id} className="border-b border-border last:border-0">
                    <td className="px-4 py-2 font-mono text-xs">{item.id.slice(0, 12)}</td>
                    <td className="px-3 py-2">
                      <Link href={`/t/${item.task_id}`} className="hover:underline">
                        {item.task_id.slice(0, 12)}
                      </Link>
                    </td>
                    <td className="px-3 py-2 text-text-secondary">{item.status}</td>
                    <td className="px-3 py-2 tabular-nums">
                      {formatNumber(item.usage.totals.total_tokens)}
                    </td>
                    <td className="px-3 py-2 tabular-nums">
                      {formatMoney(item.usage.totals.cost_usd)}
                    </td>
                    <td className="px-4 py-2">
                      <button
                        type="button"
                        onClick={() => void showSessionRequests(item.id)}
                        className="rounded border border-border px-2 py-1 text-xs hover:bg-sidebar"
                      >
                        {expandedSession === item.id ? "收起" : "查看"}
                      </button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
        {expandedSession && (
          <div className="mt-2 overflow-x-auto rounded-lg border border-border bg-sidebar">
            {sessionRequests.length === 0 ? (
              <p className="px-4 py-4 text-xs text-text-secondary">没有关联的 Gateway 请求。</p>
            ) : (
              <table className="w-full min-w-[720px] text-xs">
                <thead>
                  <tr className="border-b border-border text-left text-text-secondary">
                    <th className="px-4 py-2 font-medium">请求</th>
                    <th className="px-3 py-2 font-medium">模型</th>
                    <th className="px-3 py-2 font-medium">Token</th>
                    <th className="px-3 py-2 font-medium">成本</th>
                    <th className="px-4 py-2 font-medium">状态</th>
                  </tr>
                </thead>
                <tbody>
                  {sessionRequests.map((request) => (
                    <tr key={request.id} className="border-b border-border last:border-0">
                      <td className="px-4 py-2 font-mono">{request.id.slice(0, 10)}</td>
                      <td className="px-3 py-2">{request.model_resolved ?? request.model_requested}</td>
                      <td className="px-3 py-2 tabular-nums">{formatNumber(request.total_tokens)}</td>
                      <td className="px-3 py-2 tabular-nums">
                        {formatMoney(request.cost_usd)}
                      </td>
                      <td className="px-4 py-2">{request.status}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            )}
          </div>
        )}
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
                  <th className="px-3 py-2 font-medium">{settings?.allowance_display === "used" ? "已用" : "剩余"}</th>
                  <th className="px-4 py-2 font-medium">读取时间</th>
                </tr>
              </thead>
              <tbody>
                {quotaHistory.map((quota) => (
                  <tr key={quota.id} className="border-b border-border last:border-0">
                    <td className="px-4 py-2">
                      {accountNames.get(quota.account_id) ?? quota.account_id}
                    </td>
                    <td className="px-3 py-2 text-text-secondary">{quota.window_name}</td>
                    <td className="px-3 py-2 tabular-nums">
                      {settings?.allowance_display === "used"
                        ? `${Math.max(0, quota.limit_value - quota.remaining)} / ${quota.limit_value} ${quota.unit}`
                        : `${quota.remaining} / ${quota.limit_value} ${quota.unit}`}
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
