"use client";

import { useEffect, useMemo, useState } from "react";

import { ManagementPageHeader, MetricCard } from "@/components/ui/ManagementPage";
import {
  cancelSubscriptionOAuth,
  completeSubscriptionOAuth,
  discoverSubscriptions,
  getSubscriptionOAuth,
  startSubscriptionOAuth,
  type SubscriptionOAuthFlow,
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
  const [oauthProvider, setOauthProvider] = useState("codex");
  const [flow, setFlow] = useState<SubscriptionOAuthFlow | null>(null);
  const [callback, setCallback] = useState("");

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

  const flowId = flow?.id;
  const flowState = flow?.state;

  useEffect(() => {
    if (!flowId || flowState !== "waiting") return;
    const timer = window.setInterval(() => {
      getSubscriptionOAuth(flowId)
        .then((next) => {
          setFlow(next);
          if (next.state === "done") void load();
        })
        .catch(() => undefined);
    }, 1000);
    return () => window.clearInterval(timer);
  }, [flowId, flowState]);

  const startOAuth = async () => {
    setError(null);
    setMessage(null);
    try {
      setFlow(await startSubscriptionOAuth(oauthProvider));
    } catch (err) {
      setError(err instanceof Error ? err.message : "启动 OAuth 失败");
    }
  };

  const completeOAuth = async () => {
    if (!flow || !callback.trim()) return;
    try {
      const next = await completeSubscriptionOAuth(flow.id, callback.trim());
      setFlow(next);
      if (next.state === "done") {
        setCallback("");
        await load();
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : "完成 OAuth 失败");
    }
  };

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
      <div className="mb-4 rounded-lg border border-border bg-surface p-4">
        <div className="flex flex-wrap items-center gap-2">
          <h2 className="text-sm font-medium">OAuth 登录</h2>
          <select value={oauthProvider} onChange={(event) => setOauthProvider(event.target.value)} className="rounded-lg border border-border px-3 py-1.5 text-sm">
            <option value="codex">ChatGPT / Codex</option>
            <option value="copilot">GitHub Copilot</option>
            <option value="gemini">Gemini</option>
            <option value="antigravity">Antigravity</option>
            <option value="claude">Claude Code CLI</option>
            <option value="grok">Grok CLI</option>
          </select>
          <button type="button" onClick={() => void startOAuth()} className="rounded-lg bg-accent px-3 py-1.5 text-sm text-white">开始登录</button>
          {flow && (
            <>
              <span className="text-xs text-text-secondary">
                {flow.state === "waiting" ? "等待完成" : flow.state === "done" ? `已登录 ${flow.user ?? ""}` : flow.error ?? flow.state}
              </span>
              {flow.state === "waiting" && (
                <button
                  type="button"
                  onClick={() =>
                    void cancelSubscriptionOAuth(flow.id).then(setFlow)
                  }
                  className="rounded-lg border border-border px-3 py-1.5 text-xs"
                >
                  取消
                </button>
              )}
            </>
          )}
        </div>
        {flow?.url && (
          <div className="mt-3 text-sm">
            <a href={flow.url} target="_blank" rel="noreferrer" className="text-accent underline">打开授权页面</a>
            {flow.code && <span className="ml-3 font-mono">验证码：{flow.code}</span>}
          </div>
        )}
        {flow?.paste_callback && flow.state === "waiting" && (
          <div className="mt-3 flex flex-wrap gap-2">
            <input value={callback} onChange={(event) => setCallback(event.target.value)} placeholder="粘贴回调 URL" className="min-w-0 flex-1 rounded-lg border border-border px-3 py-1.5 text-sm" />
            <button type="button" onClick={() => void completeOAuth()} className="rounded-lg border border-border px-3 py-1.5 text-sm">完成</button>
          </div>
        )}
      </div>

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
