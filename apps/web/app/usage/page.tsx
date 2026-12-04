"use client";

import Link from "next/link";
import { useEffect, useState } from "react";

import {
  fetchUsageSummary,
  type UsageSummary,
} from "@/lib/model-control-api";
import {
  fetchGatewayUsage,
  type GatewayUsageSummary,
} from "@/lib/gateway-api";
import {
  listRuns,
  reportUrl,
  type RunSummary,
} from "@/lib/runs-api";
import {
  EmptyState,
  ManagementPageHeader,
  MetricCard,
} from "@/components/ui/ManagementPage";

export default function UsagePage() {
  const [controlUsage, setControlUsage] = useState<UsageSummary | null>(null);
  const [gatewayUsage, setGatewayUsage] = useState<GatewayUsageSummary | null>(null);
  const [runs, setRuns] = useState<RunSummary[]>([]);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    Promise.allSettled([
      fetchUsageSummary(),
      fetchGatewayUsage(),
      listRuns(50),
    ]).then(([control, gateway, runResult]) => {
      if (control.status === "fulfilled") setControlUsage(control.value);
      if (gateway.status === "fulfilled") setGatewayUsage(gateway.value);
      if (runResult.status === "fulfilled") setRuns(runResult.value);
      if (
        control.status === "rejected" &&
        gateway.status === "rejected" &&
        runResult.status === "rejected"
      ) {
        setError("无法加载用量数据");
      }
    });
  }, []);

  const usage = gatewayUsage ?? controlUsage;

  return (
    <section className="p-6">
      <ManagementPageHeader
        title="用量"
        description="查看 Gateway、Provider 账号和 Agent 运行产生的 Token 与成本。"
        actions={
          <Link
            href="/runs"
            className="rounded-lg border border-border px-3 py-1.5 text-sm hover:bg-sidebar"
          >
            全部运行记录
          </Link>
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
          detail={`${formatNumber(usage?.input_tokens ?? 0)} 输入 / ${formatNumber(usage?.output_tokens ?? 0)} 输出`}
        />
        <MetricCard
          label="Provider 数量"
          value={usage?.providers.length ?? 0}
          detail={usage?.providers.map((item) => item.provider).join(" · ") || "还没有 Provider 调用"}
        />
        <MetricCard
          label="估算成本"
          value={`$${(usage?.cost_usd ?? 0).toFixed(4)}`}
          detail="按 Gateway 账本统计"
        />
      </div>

      {error && <p className="mb-3 text-sm text-red-500">{error}</p>}

      <div className="grid gap-6 lg:grid-cols-2">
        <div>
          <h2 className="mb-2 text-sm font-medium">Provider 账号</h2>
          <div className="overflow-hidden rounded-lg border border-border bg-surface">
            {(controlUsage?.accounts.length ?? 0) === 0 ? (
              <p className="px-4 py-8 text-sm text-text-secondary">还没有账号用量。</p>
            ) : (
              controlUsage?.accounts.map((account, index) => (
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
                      ${(account.cost_usd ?? 0).toFixed(4)}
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
                      ${(client.cost_usd ?? 0).toFixed(4)}
                    </span>
                  </span>
                </div>
              ))
            )}
          </div>
        </div>
      </div>

      <div className="mt-6">
        <h2 className="mb-2 text-sm font-medium">最近运行</h2>
        {runs.length === 0 ? (
          <EmptyState title="还没有运行记录" />
        ) : (
          <div className="overflow-x-auto rounded-lg border border-border bg-surface">
            <table className="w-full min-w-[680px] text-sm">
              <thead>
                <tr className="border-b border-border text-left text-xs text-text-secondary">
                  <th className="px-4 py-2 font-medium">Agent</th>
                  <th className="px-3 py-2 font-medium">任务</th>
                  <th className="px-3 py-2 font-medium">状态</th>
                  <th className="px-3 py-2 font-medium">Token</th>
                  <th className="px-3 py-2 font-medium">成本</th>
                  <th className="px-4 py-2 font-medium">报告</th>
                </tr>
              </thead>
              <tbody>
                {runs.slice(0, 20).map((run) => (
                  <tr key={run.session_id} className="border-b border-border last:border-0">
                    <td className="px-4 py-2">{run.agent_name ?? run.agent_type}</td>
                    <td className="max-w-60 truncate px-3 py-2 text-text-secondary">
                      {run.task_title ?? "—"}
                    </td>
                    <td className="px-3 py-2 text-xs">{run.status}</td>
                    <td className="px-3 py-2 tabular-nums">
                      {formatNumber(run.total_tokens)}
                    </td>
                    <td className="px-3 py-2 tabular-nums">
                      ${run.total_cost.toFixed(4)}
                    </td>
                    <td className="px-4 py-2">
                      <a
                        href={reportUrl(run.session_id)}
                        target="_blank"
                        rel="noreferrer"
                        className="text-accent hover:underline"
                      >
                        查看
                      </a>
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
