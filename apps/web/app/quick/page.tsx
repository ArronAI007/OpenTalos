"use client";

import Link from "next/link";
import { useEffect, useState } from "react";

import { shouldShowPanelExtra } from "@/lib/desktop-preferences";
import { fetchGatewayUsage, type GatewayUsageSummary } from "@/lib/gateway-api";
import { getAppSettings, type AppSettings } from "@/lib/settings-api";
import { listQuotaSnapshots, type QuotaSnapshot } from "@/lib/model-control-api";
import { listSessions, type AgentSession } from "@/lib/session-api";

export default function QuickPanelPage() {
  const [usage, setUsage] = useState<GatewayUsageSummary | null>(null);
  const [quotas, setQuotas] = useState<QuotaSnapshot[]>([]);
  const [sessions, setSessions] = useState<AgentSession[]>([]);
  const [settings, setSettings] = useState<AppSettings | null>(null);

  useEffect(() => {
    Promise.allSettled([
      fetchGatewayUsage(),
      listQuotaSnapshots(),
      listSessions({ limit: 8 }),
      getAppSettings(),
    ]).then(([usageResult, quotaResult, sessionResult, settingsResult]) => {
      if (usageResult.status === "fulfilled") setUsage(usageResult.value);
      if (quotaResult.status === "fulfilled") setQuotas(quotaResult.value);
      if (sessionResult.status === "fulfilled") setSessions(sessionResult.value);
      if (settingsResult.status === "fulfilled") setSettings(settingsResult.value);
    });
  }, []);

  return (
    <section className="p-6">
      <h1 className="text-xl font-semibold">Quick Panel</h1>
      <p className="mt-1 text-sm text-text-secondary">用量、配额和最近 Session 的快速视图。</p>

      <div className="mt-5 grid gap-3 sm:grid-cols-3">
        <div className="rounded-lg border border-border bg-surface p-4">
          <p className="text-xs text-text-secondary">Token</p>
          <p className="mt-1 text-2xl font-semibold">{usage?.total_tokens ?? 0}</p>
        </div>
        <div className="rounded-lg border border-border bg-surface p-4">
          <p className="text-xs text-text-secondary">成本</p>
          <p className="mt-1 text-2xl font-semibold">{usage?.currency ?? "USD"} {(usage?.cost_usd ?? 0).toFixed(4)}</p>
        </div>
        <div className="rounded-lg border border-border bg-surface p-4">
          <p className="text-xs text-text-secondary">请求</p>
          <p className="mt-1 text-2xl font-semibold">{usage?.requests ?? 0}</p>
        </div>
      </div>

      {shouldShowPanelExtra(settings) && (
        <div className="mt-5 rounded-lg border border-border bg-surface p-4">
          <p className="text-xs font-medium text-text-secondary">面板附加信息</p>
          <p className="mt-2 text-sm">
            今日请求 {usage?.requests ?? 0} 次 · 最近 Session {sessions.length} 个
          </p>
        </div>
      )}

      <div className="mt-5 grid gap-5 lg:grid-cols-2">
        <div className="rounded-lg border border-border bg-surface">
          <div className="border-b border-border px-4 py-3 text-sm font-medium">配额</div>
          <div className="divide-y divide-border">
            {quotas.map((quota) => (
              <div key={quota.id} className="px-4 py-2 text-sm">
                <p className="font-medium">{quota.window_name}</p>
                <p className="text-xs text-text-secondary">{quota.remaining}/{quota.limit_value} {quota.unit}</p>
              </div>
            ))}
            {quotas.length === 0 && <p className="px-4 py-6 text-sm text-text-secondary">还没有配额快照。</p>}
          </div>
        </div>
        <div className="rounded-lg border border-border bg-surface">
          <div className="border-b border-border px-4 py-3 text-sm font-medium">最近 Session</div>
          <div className="divide-y divide-border">
            {sessions.map((session) => (
              <Link key={session.id} href={`/t/${session.task_id}`} className="block px-4 py-2 text-sm hover:bg-sidebar">
                <p className="font-mono text-xs">{session.id.slice(0, 12)} · {session.status}</p>
                <p className="text-xs text-text-secondary">{session.usage.totals.total_tokens} tokens · {session.usage.totals.cost_usd.toFixed(4)} {session.usage.currency}</p>
              </Link>
            ))}
            {sessions.length === 0 && <p className="px-4 py-6 text-sm text-text-secondary">还没有 Session。</p>}
          </div>
        </div>
      </div>

      <div className="mt-5 flex flex-wrap gap-2 text-sm">
        <Link href="/usage" className="rounded-lg border border-border px-3 py-1.5 hover:bg-sidebar">用量</Link>
        <Link href="/providers" className="rounded-lg border border-border px-3 py-1.5 hover:bg-sidebar">供应商</Link>
        <Link href="/subscriptions" className="rounded-lg border border-border px-3 py-1.5 hover:bg-sidebar">订阅池</Link>
      </div>
    </section>
  );
}
