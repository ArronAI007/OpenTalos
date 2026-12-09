"use client";

import { useEffect, useState } from "react";

import { fetchUsageContext, type UsageContextResponse } from "@/lib/model-control-api";
import { type UsagePeriod, usageRange } from "@/lib/usage-range";
import {
  canonicalModelName,
  displayProvider,
  normalizeAgentName,
} from "@/lib/usage-attribution";

const PERIODS = [["today", "今天"], ["7d", "7 天"], ["30d", "30 天"]] as const;

function compact(value: number): string {
  if (value >= 1_000_000_000) return `${(value / 1_000_000_000).toFixed(2)}B`;
  if (value >= 1_000_000) return `${(value / 1_000_000).toFixed(value >= 10_000_000 ? 0 : 1)}M`;
  if (value >= 1_000) return `${(value / 1_000).toFixed(value >= 10_000 ? 0 : 1)}K`;
  return String(Math.round(value));
}

function money(value: number): string {
  return `$${value.toFixed(value < 0.01 ? 3 : 2)}`;
}

function localStart(period: string, dayStart: number): string | undefined {
  return usageRange(period as UsagePeriod, dayStart).start;
}

function AgentCard({ agent }: { agent: UsageContextResponse["agents"][number] }) {
  const isClaude = agent.agent === "Claude Code";
  const cacheLike = agent.cache_hit_rate > 0;
  const pct = agent.max_context > 0 ? Math.min(100, (agent.avg_context / agent.max_context) * 100) : 0;
  return (
    <div className="rounded-xl border border-border bg-surface p-5">
      <div className="flex items-center justify-between"><h3 className="text-base font-semibold">{normalizeAgentName(agent.agent)}</h3><span className="text-[10px] text-text-secondary">{agent.requests} 次调用</span></div>
      <div className="mt-4 border-t border-border pt-3">
        <p className="text-sm font-medium">{isClaude ? "提示缓存 · 主对话" : "自动压缩"}</p>
        <p className="mt-1 text-[10px] text-text-secondary">{isClaude ? "Agent 的默认值" : agent.compactions ? "长对话上下文压缩" : "等待足够的调用样本"}</p>
        <p className="mt-3 text-[10px] text-text-secondary">现在</p>
        <p className="mt-1 text-3xl font-semibold tabular-nums">{isClaude ? (agent.requests ? `${agent.cache_hit_rate.toFixed(1)}%` : "默认") : compact(agent.compaction_threshold ?? agent.avg_context)}</p>
        {isClaude ? (
          <p className="mt-2 text-xs text-text-secondary">{agent.requests ? `缓存命中率 ${agent.cache_hit_rate.toFixed(1)}%` : "这段时间的调用太少，还算不出建议"}</p>
        ) : (
          <>
            <div className="mt-3 h-2 overflow-hidden rounded-full bg-sidebar"><div className="h-full rounded-full bg-accent" style={{ width: `${pct}%` }} /></div>
            <div className="mt-1 flex justify-between text-[10px] text-text-secondary"><span>平均 {compact(agent.avg_context)}</span><span>峰值 {compact(agent.max_context)}</span></div>
            {agent.compactions > 0 ? <p className="mt-2 text-xs text-emerald-600">过去这段时间共压缩 {agent.compactions} 次，平均阈值 {compact(agent.compaction_threshold ?? agent.avg_context)}</p> : <p className="mt-2 text-xs text-text-secondary">这段时间还没有压缩记录</p>}
          </>
        )}
        <div className="mt-3 flex items-center justify-between text-[10px] text-text-secondary"><span>{cacheLike ? "已有缓存命中" : "暂无缓存数据"}</span><span>{money(agent.cost_usd)}</span></div>
      </div>
    </div>
  );
}

export function ContextPanel({
  refreshTick,
  active,
  dayStart = 0,
  range,
  provider,
}: {
  refreshTick: number;
  active: boolean;
  dayStart?: number;
  range?: { start?: string; end?: string };
  provider?: string;
}) {
  const [period, setPeriod] = useState<(typeof PERIODS)[number][0]>("7d");
  const [data, setData] = useState<UsageContextResponse | null>(null);
  const [lastUpdated, setLastUpdated] = useState<Date | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (!active) return;
    fetchUsageContext({
      start: range?.start ?? localStart(period, dayStart),
      end: range?.end,
      provider: provider || undefined,
    })
      .then((value) => { setData(value); setLastUpdated(new Date()); setError(null); })
      .catch((reason) => setError(reason instanceof Error ? reason.message : "加载上下文失败"));
  }, [period, refreshTick, active, dayStart, range, provider]);

  return (
    <div className="mt-6 space-y-6">
      <div className="flex flex-wrap items-center gap-2">
        {!range && PERIODS.map(([id, label]) => <button key={id} type="button" onClick={() => setPeriod(id)} className={`rounded-lg border px-3 py-1.5 text-xs ${period === id ? "border-accent text-accent" : "border-border text-text-secondary"}`}>{label}</button>)}
        <span className="flex-1" />
        <span className="text-[10px] text-text-secondary">{lastUpdated ? `更新于 ${lastUpdated.toLocaleTimeString("zh-CN", { hour12: false })}` : ""}</span>
      </div>
      {error && <p className="text-sm text-red-500">{error}</p>}
      <div><h2 className="text-sm font-medium">为你调优</h2><p className="mt-1 max-w-3xl text-xs leading-5 text-text-secondary">用你这段自己的调用（来自 Agent 的会话文件）逐个设置重放：按你的用法，哪组设置花的 Token 最少。Token 按厂商计费方式加权。</p></div>
      <div className="grid gap-4 lg:grid-cols-2">
        {(data?.agents ?? []).map((agent) => <AgentCard key={agent.agent} agent={agent} />)}
        {data && data.agents.length === 0 && <div className="rounded-xl border border-dashed border-border p-8 text-center text-sm text-text-secondary lg:col-span-2">当前时间范围没有会话调用。</div>}
      </div>
      <div className="border-t border-border pt-5">
        <h2 className="text-sm font-medium">经过 Gateway 的</h2>
        <p className="mt-1 text-xs text-text-secondary">每个 Agent 的提示词里装了什么，由 Gateway 读取；评分和标签根据所选时间范围内的请求算出。</p>
        {data?.gateway_contexts.length ? (
          <div className="mt-3 overflow-x-auto rounded-lg border border-border bg-surface"><table className="w-full min-w-[640px] text-xs"><thead><tr className="border-b border-border text-left text-text-secondary"><th className="px-4 py-2">模型</th><th className="px-3 py-2">Provider / 账号</th><th className="px-3 py-2">请求</th><th className="px-3 py-2">平均输入</th><th className="px-3 py-2">上下文窗口</th><th className="px-3 py-2">占用</th></tr></thead><tbody>{data.gateway_contexts.map((item) => <tr key={`${item.model_resolved}-${item.account_name}`} className="border-b border-border last:border-0"><td className="px-4 py-2 font-mono">{canonicalModelName(item.model_resolved)}</td><td className="px-3 py-2">{item.provider ? displayProvider(item.provider) : "—"} / {item.account_name ?? "—"}</td><td className="px-3 py-2 tabular-nums">{item.requests}</td><td className="px-3 py-2 tabular-nums">{compact(item.avg_input_tokens)}</td><td className="px-3 py-2 tabular-nums">{compact(item.context_window)}</td><td className="px-3 py-2 tabular-nums">{(item.avg_input_tokens / item.context_window * 100).toFixed(1)}%</td></tr>)}</tbody></table></div>
        ) : (
          <div className="mt-3 rounded-xl border border-dashed border-border px-6 py-12 text-center"><p className="text-sm font-medium">还没有读到提示词</p><p className="mt-2 text-xs text-text-secondary">OpenTalos 不在本地保存提示词内容；经 Gateway 发出的请求会在这里显示上下文占用。</p></div>
        )}
      </div>
    </div>
  );
}
