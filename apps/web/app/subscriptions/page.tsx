"use client";

import { useEffect, useMemo, useState } from "react";

import { ManagementPageHeader, MetricCard } from "@/components/ui/ManagementPage";
import {
  discoverSubscriptions,
  listSubscriptions,
  listSubscriptionWarmups,
  refreshSubscription,
  scheduleSubscriptionWarmup,
  type SubscriptionAccount,
  type WarmupSchedule,
} from "@/lib/m7-api";

export default function SubscriptionsPage() {
  const [accounts, setAccounts] = useState<SubscriptionAccount[]>([]);
  const [warmups, setWarmups] = useState<WarmupSchedule[]>([]);
  const [atTime, setAtTime] = useState("08:00");
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const load = async () => {
    const [nextAccounts, nextWarmups] = await Promise.all([
      listSubscriptions(),
      listSubscriptionWarmups(),
    ]);
    setAccounts(nextAccounts);
    setWarmups(nextWarmups);
  };

  useEffect(() => {
    queueMicrotask(() => {
      void load().catch(() => setError("无法加载订阅账号池"));
    });
  }, []);

  const pools = useMemo(() => {
    const map = new Map<string, SubscriptionAccount[]>();
    for (const account of accounts) {
      map.set(account.provider, [...(map.get(account.provider) ?? []), account]);
    }
    return [...map.entries()];
  }, [accounts]);

  const run = async (action: () => Promise<unknown>, text: string) => {
    setBusy(true);
    setError(null);
    setMessage(null);
    try {
      await action();
      await load();
      setMessage(text);
    } catch (err) {
      setError(err instanceof Error ? err.message : "操作失败");
    } finally {
      setBusy(false);
    }
  };

  return (
    <section className="p-6">
      <ManagementPageHeader
        title="订阅账号池"
        description="把本机 Claude、ChatGPT、Copilot、Gemini、Grok 等登录账号汇成一个可复用池。"
        actions={
          <button type="button" onClick={() => void run(discoverSubscriptions, "账号扫描完成")} disabled={busy} className="rounded-lg bg-accent px-3 py-1.5 text-sm text-white disabled:opacity-50">
            扫描本机账号
          </button>
        }
      />
      <div className="mb-5 grid gap-2 sm:grid-cols-2 xl:grid-cols-4">
        <MetricCard label="订阅账号" value={accounts.length} detail={`${pools.length} 个 Provider`} />
        <MetricCard label="已登录" value={accounts.filter((item) => item.signed_in).length} detail="可参与路由" />
        <MetricCard label="Warm-up" value={warmups.length} detail="每日/重置预热" />
        <MetricCard label="模型" value={new Set(accounts.flatMap((item) => item.models)).size} detail="账号声明模型" />
      </div>
      {message && <p className="mb-3 text-sm text-emerald-600">{message}</p>}
      {error && <p className="mb-3 text-sm text-red-500">{error}</p>}
      <div className="mb-4 flex items-center gap-2 text-sm">
        <span className="text-text-secondary">每日预热时间</span>
        <input type="time" value={atTime} onChange={(event) => setAtTime(event.target.value)} className="rounded-lg border border-border px-3 py-1.5" />
      </div>
      <div className="space-y-4">
        {pools.map(([provider, items]) => (
          <div key={provider} className="rounded-lg border border-border bg-surface">
            <div className="flex items-center gap-2 border-b border-border px-4 py-3">
              <h2 className="text-sm font-medium">{provider}</h2>
              <span className="text-xs text-text-secondary">{items.filter((item) => item.signed_in).length}/{items.length} 已登录</span>
            </div>
            <div className="divide-y divide-border">
              {items.map((account) => {
                const warmup = warmups.find((item) => item.account_id === account.id);
                return (
                  <div key={account.id} className="flex flex-wrap items-center gap-3 px-4 py-3">
                    <div className="min-w-0 flex-1">
                      <p className="text-sm font-medium">{account.name}</p>
                      <p className="truncate text-xs text-text-secondary">{account.models.join(" · ") || "未声明模型"} · 上次刷新 {account.last_refreshed_at}</p>
                    </div>
                    <span className={account.signed_in ? "text-xs text-emerald-600" : "text-xs text-text-secondary"}>{account.signed_in ? "已登录" : "未登录"}</span>
                    <button type="button" disabled={busy} onClick={() => void run(() => refreshSubscription(account.id), "账号状态已刷新")} className="rounded-lg border border-border px-3 py-1.5 text-xs hover:bg-sidebar disabled:opacity-50">刷新</button>
                    <button type="button" disabled={busy} onClick={() => void run(() => scheduleSubscriptionWarmup({ account_id: account.id, mode: "daily", at_time: atTime }), "Warm-up 计划已保存")} className="rounded-lg border border-border px-3 py-1.5 text-xs hover:bg-sidebar disabled:opacity-50">
                      {warmup ? `预热 ${warmup.at_time}` : "设置预热"}
                    </button>
                  </div>
                );
              })}
            </div>
          </div>
        ))}
        {pools.length === 0 && <p className="rounded-lg border border-border bg-surface px-4 py-10 text-sm text-text-secondary">还没有订阅账号。点击“扫描本机账号”。</p>}
      </div>
    </section>
  );
}
