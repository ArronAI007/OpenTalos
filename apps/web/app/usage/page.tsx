"use client";

import Link from "next/link";
import { useEffect, useState } from "react";

import {
  fetchUsageSummary,
  listProviderAccounts,
  listQuotaHistory,
  listQuotaSnapshots,
  usageCsvUrl,
  type ProviderAccount,
  type QuotaSnapshot,
  type UsageSummary,
} from "@/lib/model-control-api";
import {
  fetchGatewayUsage,
  type GatewayUsageSummary,
} from "@/lib/gateway-api";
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
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    Promise.allSettled([
      fetchUsageSummary(),
      fetchGatewayUsage(),
      listQuotaSnapshots(),
      listProviderAccounts(),
      listQuotaHistory({ limit: 50 }),
    ]).then(([control, gateway, nextQuotas, nextAccounts, nextHistory]) => {
      if (control.status === "fulfilled") setControlUsage(control.value);
      if (gateway.status === "fulfilled") setGatewayUsage(gateway.value);
      if (nextQuotas.status === "fulfilled") setQuotas(nextQuotas.value);
      if (nextAccounts.status === "fulfilled") setAccounts(nextAccounts.value);
      if (nextHistory.status === "fulfilled") setQuotaHistory(nextHistory.value);
      if (control.status === "rejected" && gateway.status === "rejected") {
        setError("无法加载用量数据");
      }
    });
  }, []);

  const usage = gatewayUsage ?? controlUsage;
  const accountNames = new Map(accounts.map((account) => [account.id, account.name]));
  const formatMoney = (value: number) =>
    `${usage?.currency ?? "USD"} ${value.toFixed(4)}`;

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

      <div className="mb-5 grid gap-2 sm:grid-cols-2 xl:grid-cols-4">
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

      {error && <p className="mb-3 text-sm text-red-500">{error}</p>}

      <div className="grid gap-6 lg:grid-cols-2">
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

      <div className="mt-6">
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
                  <th className="px-3 py-2 font-medium">剩余</th>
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
                      {quota.remaining} / {quota.limit_value} {quota.unit}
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

      <div className="mt-6">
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
                  <th className="px-3 py-2 font-medium">剩余</th>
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
                      {quota.remaining} / {quota.limit_value} {quota.unit}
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
    </section>
  );
}

function formatNumber(value: number): string {
  return new Intl.NumberFormat("zh-CN", { notation: "compact" }).format(value);
}
