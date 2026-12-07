"use client";

import { useEffect, useMemo, useState, type ReactNode } from "react";

import {
  fetchUsageSessions,
  type UsageSessionRow,
  type UsageSessionsResponse,
} from "@/lib/model-control-api";

const PERIODS = [
  ["today", "今天"],
  ["7d", "7 天"],
  ["30d", "30 天"],
  ["90d", "90 天"],
  ["all", "全部"],
] as const;

function compact(value: number): string {
  if (value >= 1_000_000_000) return `${(value / 1_000_000_000).toFixed(2)}B`;
  if (value >= 1_000_000) return `${(value / 1_000_000).toFixed(value >= 10_000_000 ? 0 : 1)}M`;
  if (value >= 1_000) return `${(value / 1_000).toFixed(value >= 10_000 ? 0 : 1)}K`;
  return String(Math.round(value));
}

function money(value: number): string {
  return `$${value.toFixed(value < 0.01 ? 3 : 2)}`;
}

function formatBytes(value: number): string {
  if (!value) return "—";
  if (value >= 1024 * 1024) return `${(value / (1024 * 1024)).toFixed(0)} MB`;
  if (value >= 1024) return `${(value / 1024).toFixed(0)} KB`;
  return `${value} B`;
}

function duration(seconds: number): string {
  if (!seconds) return "—";
  const hours = Math.floor(seconds / 3600);
  const minutes = Math.floor((seconds % 3600) / 60);
  return hours ? `${hours}小时 ${minutes}分` : `${minutes}分`;
}

function relativeTime(value: string): string {
  if (!value) return "";
  const timestamp = new Date(value).getTime();
  if (!Number.isFinite(timestamp)) return "";
  const minutes = Math.max(0, Math.floor((Date.now() - timestamp) / 60000));
  if (minutes < 1) return "刚刚";
  if (minutes < 60) return `${minutes} 分钟前`;
  const hours = Math.floor(minutes / 60);
  if (hours < 24) return `${hours} 小时前`;
  return `${Math.floor(hours / 24)} 天前`;
}

function localStamp(period: string): { start?: string } {
  const now = new Date();
  const start = new Date(now);
  if (period === "all") return {};
  if (period === "today") start.setHours(0, 0, 0, 0);
  else {
    const days = period === "7d" ? 7 : period === "30d" ? 30 : 90;
    start.setDate(start.getDate() - days);
    start.setHours(0, 0, 0, 0);
  }
  const pad = (value: number) => String(value).padStart(2, "0");
  return {
    start: `${start.getFullYear()}-${pad(start.getMonth() + 1)}-${pad(start.getDate())}T${pad(start.getHours())}:${pad(start.getMinutes())}:${pad(start.getSeconds())}`,
  };
}

function trendValue(item: UsageSessionsResponse["daily"][number], metric: string): number {
  if (metric === "output") return item.output_tokens;
  if (metric === "messages") return item.requests;
  if (metric === "sessions") return item.sessions;
  if (metric === "cost") return item.cost_usd;
  if (metric === "active") return item.duration_ms / 1000;
  return item.tokens;
}

function shapeRows(data: UsageSessionsResponse, metric: string) {
  if (metric === "messages") return data.shape;
  const buckets = metric === "duration"
    ? [[0, 300], [300, 1800], [1800, 3600], [3600, 10800], [10800, null]] as const
    : [[0, 0], [1, 10], [11, 50], [51, 200], [201, null]] as const;
  const value = (item: UsageSessionRow) => metric === "duration" ? item.active_seconds : item.tool_calls;
  return buckets.map(([low, high]) => ({
    label: high === null ? `${low}+` : low === high ? String(low) : `${low}–${high}`,
    sessions: data.sessions.filter((item) => value(item) >= low && (high === null || value(item) <= high)).length,
  }));
}

export function SessionsPanel() {
  const [period, setPeriod] = useState<(typeof PERIODS)[number][0]>("30d");
  const [agent, setAgent] = useState("");
  const [model, setModel] = useState("");
  const [project, setProject] = useState("");
  const [search, setSearch] = useState("");
  const [tick, setTick] = useState(0);
  const [refreshSeconds, setRefreshSeconds] = useState(5);
  const [includeCache, setIncludeCache] = useState(false);
  const [hoveredDay, setHoveredDay] = useState<{ day: string; x: number; y: number } | null>(null);
  const [lastUpdated, setLastUpdated] = useState<Date | null>(null);
  const [data, setData] = useState<UsageSessionsResponse | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [trendMetric, setTrendMetric] = useState("tokens");
  const [shapeMetric, setShapeMetric] = useState("messages");
  const [topMetric, setTopMetric] = useState("tokens");
  const [expanded, setExpanded] = useState<string | null>(null);

  useEffect(() => {
    if (!refreshSeconds) return;
    const timer = window.setTimeout(() => setTick((value) => value + 1), refreshSeconds * 1000);
    return () => window.clearTimeout(timer);
  }, [refreshSeconds, tick]);

  useEffect(() => {
    fetchUsageSessions({
      ...localStamp(period),
      agent: agent || undefined,
      model: model || undefined,
      project: project || undefined,
      limit: 100,
      offset: 0,
    })
      .then((value) => { setData(value); setError(null); setLastUpdated(new Date()); })
      .catch((reason) => setError(reason instanceof Error ? reason.message : "加载会话失败"));
  }, [period, agent, model, project, tick]);

  /* eslint-disable react-hooks/set-state-in-effect */
  useEffect(() => {
    if (!data) return;
    if (agent && !data.sessions.some((item) => item.agent === agent)) setAgent("");
    if (model && !data.models.some((item) => item.model === model)) setModel("");
  }, [data, agent, model]);
  /* eslint-enable react-hooks/set-state-in-effect */

  const dailyValue = (item: UsageSessionsResponse["daily"][number]) =>
    trendMetric === "tokens"
      ? item.tokens + (includeCache ? item.cached_tokens : 0)
      : trendValue(item, trendMetric);
  const dailyMax = Math.max(...(data?.daily.map(dailyValue) ?? [1]), 1);
  const hourMax = Math.max(...(data?.hourly.map((item) => item.tokens) ?? [1]), 1);
  const projectMax = Math.max(...(data?.projects.map((item) => item.tokens) ?? [1]), 1);
  const modelMax = Math.max(...(data?.models.map((item) => item.tokens) ?? [1]), 1);
  const topSessions = useMemo(() => {
    const rows = [...(data?.sessions ?? [])];
    if (topMetric === "cost") rows.sort((a, b) => b.cost_usd - a.cost_usd);
    else if (topMetric === "active") rows.sort((a, b) => b.active_seconds - a.active_seconds);
    else rows.sort((a, b) => b.tokens - a.tokens);
    return rows.slice(0, 5);
  }, [data?.sessions, topMetric]);
  const recentSessions = useMemo(() => {
    const needle = search.trim().toLowerCase();
    return [...(data?.sessions ?? [])]
      .filter((item) => !needle || `${item.title} ${item.project} ${item.agent} ${item.models.join(" ")}`.toLowerCase().includes(needle))
      .sort((a, b) => b.finished_at.localeCompare(a.finished_at))
      .slice(0, 8);
  }, [data?.sessions, search]);
  const recentGroups = useMemo(() => {
    const groups = new Map<string, UsageSessionRow[]>();
    for (const item of recentSessions) {
      const list = groups.get(item.project) ?? [];
      list.push(item);
      groups.set(item.project, list);
    }
    return [...groups.entries()];
  }, [recentSessions]);
  const toolWeeks = useMemo(() => {
    const counts = new Map<string, number>();
    for (const item of data?.tool_series ?? []) counts.set(item.week, (counts.get(item.week) ?? 0) + item.calls);
    return [...counts.entries()].sort(([a], [b]) => a.localeCompare(b)).slice(-10);
  }, [data?.tool_series]);

  const sortedTokens = [...(data?.sessions ?? [])].map((item) => item.tokens).sort((a, b) => a - b);
  const medianTokens = sortedTokens.length ? sortedTokens[Math.floor(sortedTokens.length / 2)] : 0;
  const p90Tokens = sortedTokens.length ? sortedTokens[Math.min(sortedTokens.length - 1, Math.floor(sortedTokens.length * 0.9))] : 0;
  const summaryTokens = (data?.summary.tokens ?? 0) + (includeCache ? (data?.summary.cached_tokens ?? 0) : 0);
  const busiest = (data?.hourly ?? []).reduce<{ weekday: string; hour: number; tokens: number } | null>((best, item) => !best || item.tokens > best.tokens ? item : best, null);
  const weekdayNames = ["周日", "周一", "周二", "周三", "周四", "周五", "周六"];
  const topProjectShare = data && data.projects.length && data.summary.tokens > 0 ? Math.round((data.projects[0].tokens / data.summary.tokens) * 100) : 0;

  if (error && !data) return <p className="rounded-lg border border-border bg-surface p-6 text-sm text-red-500">{error}</p>;
  if (!data) return <p className="p-6 text-sm text-text-secondary">正在加载会话数据…</p>;

  const shapes = shapeRows(data, shapeMetric);
  const shapeMax = Math.max(...shapes.map((item) => item.sessions), 1);

  return (
    <div className="mt-6 space-y-4">
      <div className="flex flex-wrap items-center gap-2">
        {PERIODS.map(([id, label]) => <button key={id} type="button" onClick={() => setPeriod(id)} className={`rounded-lg border px-3 py-1.5 text-xs ${period === id ? "border-accent text-accent" : "border-border text-text-secondary"}`}>{label}</button>)}
        <span className="mx-2 h-4 w-px bg-border" />
        <select value={agent} onChange={(event) => setAgent(event.target.value)} className="rounded-lg border border-border bg-surface px-2 py-1.5 text-xs"><option value="">全部 Agent</option>{[...new Set(data.sessions.map((item) => item.agent))].map((item) => <option key={item}>{item}</option>)}</select>
        <select value={model} onChange={(event) => setModel(event.target.value)} className="rounded-lg border border-border bg-surface px-2 py-1.5 text-xs"><option value="">全部模型</option>{data.models.map((item) => <option key={item.model}>{item.model}</option>)}</select>
        <select value={project} onChange={(event) => setProject(event.target.value)} className="rounded-lg border border-border bg-surface px-2 py-1.5 text-xs"><option value="">全部文件夹</option>{data.filters.projects.map((item) => <option key={item}>{item}</option>)}</select>
        <span className="flex-1" />
        <button type="button" onClick={() => setTick((value) => value + 1)} className="rounded-lg border border-border px-3 py-1.5 text-xs">刷新</button>
        <span className="text-[10px] text-text-secondary">{lastUpdated ? `更新于 ${lastUpdated.toLocaleTimeString("zh-CN", { hour12: false })}` : ""}</span>
        <select value={refreshSeconds} onChange={(event) => setRefreshSeconds(Number(event.target.value))} className="rounded-lg border border-border bg-surface px-2 py-1.5 text-xs" title="刷新周期"><option value={5}>5 秒</option><option value={10}>10 秒</option><option value={30}>30 秒</option><option value={60}>1 分钟</option><option value={300}>5 分钟</option><option value={900}>15 分钟</option><option value={1800}>30 分钟</option><option value={0}>关闭</option></select>
        <span className="text-xs text-text-secondary">≈{money(data.summary.cost_usd)}{data.summary.unpriced_models ? `+ ${data.summary.unpriced_models} 个模型未计价` : ""}</span>
      </div>

      <div className="grid gap-2 sm:grid-cols-2 xl:grid-cols-6">
        <Stat label="会话数" value={data.summary.sessions} detail={`中位 ${compact(medianTokens)} · p90 ${compact(p90Tokens)}`} />
        <Stat label="Token" value={compact(summaryTokens)} detail={`${includeCache ? "含缓存" : "不含缓存"} · 输入 ${compact(data.summary.input_tokens)} · 输出 ${compact(data.summary.output_tokens)}`} action={<select value={includeCache ? "1" : "0"} onChange={(event) => setIncludeCache(event.target.value === "1")} className="rounded-md border border-border bg-surface px-1.5 py-0.5 text-[10px]"><option value="0">不含缓存</option><option value="1">含缓存</option></select>} />
        <Stat label="费用" value={money(data.summary.cost_usd)} detail={data.summary.unpriced_models ? `${data.summary.unpriced_models} 个模型未计价` : "全部已计价"} />
        <Stat label="缓存读取" value={compact(data.summary.cached_tokens)} detail={`命中率 ${data.summary.input_tokens + data.summary.cached_tokens ? (data.summary.cached_tokens / (data.summary.input_tokens + data.summary.cached_tokens) * 100).toFixed(1) : 0}%`} />
        <Stat label="活跃时长" value={duration(data.summary.active_seconds)} detail={`共 ${data.daily.length} 天`} />
        <Stat label="项目" value={data.summary.projects} detail={data.projects[0] ? `${data.projects[0].project} 占 ${topProjectShare}%` : "按会话工作目录"} />
      </div>

      <div className="rounded-lg border border-border bg-surface p-4">
        <div className="mb-3 flex flex-wrap items-center gap-2">
          {[["tokens", "Token"], ["output", "输出 Token"], ["messages", "消息"], ["sessions", "会话"], ["cost", "费用"], ["active", "活跃"]].map(([id, label]) => <button key={id} type="button" onClick={() => setTrendMetric(id)} className={`rounded-lg px-2.5 py-1 text-xs ${trendMetric === id ? "bg-sidebar font-medium" : "text-text-secondary"}`}>{label}</button>)}
        </div>
        <div className="flex h-44 items-end gap-1">
          {data.daily.map((item) => <div key={item.day} className="flex h-full flex-1 flex-col justify-end gap-1" onMouseEnter={(event) => setHoveredDay({ day: item.day, x: event.clientX, y: event.clientY })} onMouseMove={(event) => setHoveredDay({ day: item.day, x: event.clientX, y: event.clientY })} onMouseLeave={() => setHoveredDay(null)}><div className="rounded-t-sm bg-accent/70" style={{ height: `${Math.max(1, (dailyValue(item) / dailyMax) * 150)}px` }} /><span className="text-center text-[9px] text-text-secondary">{item.day.slice(5)}</span></div>)}
          {data.daily.length === 0 && <p className="text-xs text-text-secondary">当前范围没有会话。</p>}
        </div>
        {hoveredDay && (() => {
          const item = data.daily.find((row) => row.day === hoveredDay.day);
          if (!item) return null;
          return <div className="pointer-events-none fixed z-50 w-72 rounded-xl border border-border bg-surface p-3 shadow-xl" style={{ left: Math.min(window.innerWidth - 300, hoveredDay.x + 16), top: Math.max(12, hoveredDay.y - 140) }}><p className="text-sm font-semibold">{item.day}</p><p className="mt-1 text-xs text-text-secondary">{compact(item.tokens + (includeCache ? item.cached_tokens : 0))} Token · {money(item.cost_usd)} · {item.requests} 个请求 · {item.sessions} 个会话 · 活跃 {duration(item.duration_ms / 1000)}</p></div>;
        })()}
      </div>

      <div className="grid gap-4 lg:grid-cols-2">
        <Ranking title="项目" rows={data.projects.map((item) => ({ label: item.project, value: item.tokens, cost: item.cost_usd, detail: `${item.sessions} 个会话` }))} max={projectMax} active={project} onSelect={(value) => setProject(project === value ? "" : value)} />
        <Ranking title="模型" rows={data.models.map((item) => ({ label: item.model, value: item.tokens, cost: item.cost_usd, detail: `${item.sessions} 个会话` }))} max={modelMax} active={model} onSelect={(value) => setModel(model === value ? "" : value)} />
      </div>

      <div className="rounded-lg border border-border bg-surface p-4">
        <div className="mb-2 flex items-center justify-between"><h3 className="text-sm font-medium">按周几 · 小时</h3><span className="text-[10px] text-text-secondary">{busiest ? `最忙：${weekdayNames[Number(busiest.weekday)]} ${String(busiest.hour).padStart(2, "0")}:00` : "颜色越深，Token 越多"}</span></div>
        <div className="overflow-x-auto"><div className="grid min-w-[720px] grid-cols-[40px_repeat(24,minmax(18px,1fr))] gap-0.5">
          {["周一", "周二", "周三", "周四", "周五", "周六", "周日"].map((label, day) => <div key={label} className="contents"><span className="py-0.5 text-[9px] text-text-secondary">{label}</span>{Array.from({ length: 24 }, (_, hour) => { const item = data.hourly.find((row) => Number(row.weekday) === (day + 1) % 7 && row.hour === hour); return <div key={`${day}-${hour}`} title={`${label} ${hour}:00 · ${item?.sessions ?? 0} 会话 · ${compact(item?.tokens ?? 0)} Token`} className="h-4 rounded-[2px] bg-accent" style={{ opacity: item?.tokens ? 0.15 + (item.tokens / hourMax) * 0.85 : 0.05 }} />; })}</div>)}
        </div><div className="mt-1 grid grid-cols-[40px_repeat(24,minmax(18px,1fr))] text-[8px] text-text-secondary"><span /><span>0</span><span /><span /><span /><span /><span>6</span><span /><span /><span /><span /><span>12</span><span /><span /><span /><span /><span>18</span><span /><span /><span /><span /><span /><span /><span>23</span><span /></div></div>
      </div>

      <div className="grid gap-4 lg:grid-cols-2">
        <div className="rounded-lg border border-border bg-surface p-4">
          <div className="mb-3 flex items-center justify-between"><h3 className="text-sm font-medium">最耗会话</h3><div className="flex gap-1">{[["tokens", "Token"], ["cost", "费用"], ["active", "活跃"]].map(([id, label]) => <button key={id} type="button" onClick={() => setTopMetric(id)} className={`rounded px-2 py-1 text-[10px] ${topMetric === id ? "bg-sidebar font-medium" : "text-text-secondary"}`}>{label}</button>)}</div></div>
          {topSessions.map((item) => <SessionLine key={item.id} item={item} metric={topMetric} onClick={() => setExpanded(expanded === item.id ? null : item.id)} expanded={expanded === item.id} />)}
        </div>
        <div className="rounded-lg border border-border bg-surface p-4">
          <div className="mb-3 flex items-center justify-between"><h3 className="text-sm font-medium">会话形态</h3><div className="flex gap-1">{[["messages", "消息"], ["duration", "时长"], ["tools", "工具调用"]].map(([id, label]) => <button key={id} type="button" onClick={() => setShapeMetric(id)} className={`rounded px-2 py-1 text-[10px] ${shapeMetric === id ? "bg-sidebar font-medium" : "text-text-secondary"}`}>{label}</button>)}</div></div>
          <div className="flex h-40 items-end gap-3">{shapes.map((item) => <div key={item.label} className="flex flex-1 flex-col items-center gap-1"><div className="w-full rounded-t-sm bg-accent" style={{ height: `${Math.max(2, (item.sessions / shapeMax) * 120)}px` }} /><span className="text-[9px] text-text-secondary">{item.label}</span><span className="text-[9px] tabular-nums">{item.sessions}</span></div>)}</div>
          <p className="mt-2 text-[10px] text-text-secondary">按会话消息数 / 活跃时长 / 工具调用数分桶。</p>
        </div>
      </div>

      <div className="grid gap-4 lg:grid-cols-2">
        <div className="rounded-lg border border-border bg-surface p-4">
          <h3 className="mb-3 text-sm font-medium">常用 Skills</h3>
          <div className="space-y-3">{data.skills.slice(0, 8).map((item) => <div key={item.name} className="group -mx-2 rounded-md px-2 py-1.5 transition-colors hover:bg-sidebar"><div className="flex justify-between text-xs"><span>{item.name}</span><span className="tabular-nums">{item.calls}</span></div><div className="mt-1 h-1.5 rounded-full bg-sidebar"><div className="h-full rounded-full bg-accent transition-all group-hover:bg-accent/80" style={{ width: `${(item.calls / Math.max(...data.skills.map((row) => row.calls), 1)) * 100}%` }} /></div><p className="mt-1 text-[10px] text-text-secondary">{item.sessions} 个会话 · {item.agents.join(" / ")} · {item.projects.slice(0, 3).join(", ")}</p></div>)}{data.skills.length === 0 && <p className="text-xs text-text-secondary">会话日志没有记录 Skill 调用。</p>}</div>
        </div>
        <div className="rounded-lg border border-border bg-surface p-4">
          <div className="mb-3 flex items-center justify-between gap-2"><h3 className="text-sm font-medium">最近会话</h3><input value={search} onChange={(event) => setSearch(event.target.value)} placeholder="搜索最近会话" className="w-44 rounded-lg border border-border bg-surface px-2 py-1 text-[10px]" /></div>
          <div className="space-y-2">{recentGroups.map(([group, items]) => <div key={group} className="overflow-hidden rounded-md border border-border"><div className="flex flex-wrap items-center justify-between gap-2 bg-sidebar/60 px-3 py-2 text-[10px] text-text-secondary"><span className="font-medium text-text">{group} <span className="ml-1 font-normal">{items[0]?.cwd}</span></span><span>{relativeTime(items[0]?.finished_at ?? "")} · {items.length} 个会话</span></div><div className="px-2">{items.map((item) => <SessionLine key={item.id} item={item} metric="tokens" onClick={() => setExpanded(expanded === item.id ? null : item.id)} expanded={expanded === item.id} />)}</div></div>)}{recentGroups.length === 0 && <p className="text-xs text-text-secondary">没有匹配的会话。</p>}</div>
        </div>
      </div>

      <div className="rounded-lg border border-border bg-surface p-4">
        <div className="mb-3 flex flex-wrap items-center justify-between gap-2"><h3 className="text-sm font-medium">Tool 使用</h3><span className="text-[10px] text-text-secondary">{data.tools.reduce((sum, item) => sum + item.calls, 0).toLocaleString()} 次调用 · {data.tools.length} 种工具</span></div>
        <div className="grid gap-4 lg:grid-cols-2">
          <div className="space-y-2">{data.tools.slice(0, 8).map((item) => <div key={item.name} className="group -mx-2 rounded-md px-2 py-1.5 transition-colors hover:bg-sidebar"><div className="flex justify-between text-xs"><span>{item.name}</span><span className="tabular-nums">{item.calls.toLocaleString()}</span></div><div className="mt-1 h-1.5 rounded-full bg-sidebar"><div className="h-full rounded-full bg-amber-500 transition-all group-hover:bg-amber-400" style={{ width: `${item.share}%` }} /></div><p className="mt-1 text-[10px] text-text-secondary">{item.sessions} 个会话 · {item.share.toFixed(1)}%</p></div>)}{data.tools.length === 0 && <p className="text-xs text-text-secondary">会话日志没有记录工具调用。</p>}</div>
          <div><p className="mb-2 text-[10px] text-text-secondary">每周趋势</p><div className="flex h-32 items-end gap-2">{toolWeeks.map(([week, calls]) => <div key={week} className="flex flex-1 flex-col items-center gap-1"><div className="w-full rounded-t-sm bg-amber-500" style={{ height: `${Math.max(2, (calls / Math.max(...toolWeeks.map(([, value]) => value), 1)) * 100)}px` }} title={`${week}: ${calls} 次`} /><span className="text-[8px] text-text-secondary">{week.slice(5)}</span></div>)}</div></div>
        </div>
      </div>
    </div>
  );
}

function Stat({ label, value, detail, action }: { label: string; value: string | number; detail: string; action?: ReactNode }) {
  return <div className="rounded-lg border border-border bg-surface px-4 py-3"><div className="flex items-center justify-between gap-2"><p className="text-xs text-text-secondary">{label}</p>{action}</div><p className="mt-1 text-2xl font-semibold tabular-nums">{value}</p><p className="mt-1 text-[10px] text-text-secondary">{detail}</p></div>;
}

function Ranking({ title, rows, max, active, onSelect }: { title: string; rows: Array<{ label: string; value: number; cost: number; detail: string }>; max: number; active?: string; onSelect?: (value: string) => void }) {
  return <div className="rounded-lg border border-border bg-surface p-4"><h3 className="mb-3 text-sm font-medium">{title}</h3><div className="space-y-1">{rows.slice(0, 8).map((item) => <button key={item.label} type="button" onClick={() => onSelect?.(item.label)} className={`w-full rounded-md px-2 py-2 text-left transition-colors hover:bg-sidebar ${active === item.label ? "bg-accent/10 ring-1 ring-accent/30" : ""}`}><div className="flex justify-between gap-3 text-xs"><span className="truncate">{item.label}</span><span className="shrink-0 tabular-nums">{compact(item.value)} <span className="text-emerald-600">{money(item.cost)}</span></span></div><div className="mt-1 h-1.5 rounded-full bg-sidebar"><div className="h-full rounded-full bg-accent" style={{ width: `${(item.value / max) * 100}%` }} /></div><p className="mt-1 text-[10px] text-text-secondary">{item.detail}</p></button>)}{rows.length === 0 && <p className="text-xs text-text-secondary">没有数据。</p>}</div></div>;
}

function SessionLine({ item, metric, onClick, expanded }: { item: UsageSessionRow; metric: string; onClick?: () => void; expanded?: boolean }) {
  const [copied, setCopied] = useState(false);
  const value = metric === "cost" ? money(item.cost_usd) : metric === "active" ? duration(item.active_seconds) : compact(item.tokens);
  const models = Object.entries(item.model_tokens ?? {});
  const resume = item.agent === "Codex"
    ? `cd '${item.cwd ?? ""}' && codex resume ${item.session_id}`
    : item.agent === "Claude Code"
      ? `cd '${item.cwd ?? ""}' && claude --resume ${item.session_id}`
      : `cd '${item.cwd ?? ""}' && pi --resume ${item.session_id}`;
  const copyResume = (event: React.MouseEvent) => {
    event.stopPropagation();
    navigator.clipboard?.writeText(resume);
    setCopied(true);
    window.setTimeout(() => setCopied(false), 1500);
  };
  return (
    <div className={`-mx-2 border-b border-border px-2 py-2 transition-colors last:border-0 ${expanded ? "bg-surface" : "hover:bg-sidebar/60"}`}>
      <button type="button" onClick={onClick} className="flex w-full items-center justify-between gap-3 text-left">
        <span className="flex min-w-0 items-center gap-2">
          <span className="flex h-6 w-6 shrink-0 items-center justify-center rounded-full bg-accent/15 text-[9px] font-semibold text-accent">{item.agent === "Codex" ? "C" : item.agent === "Pi" ? "P" : "A"}</span>
          <span className="min-w-0">
            <span className="block truncate text-xs font-medium">{item.title}</span>
            <span className="mt-0.5 block truncate text-[10px] text-text-secondary">{item.project} · {item.agent} · {item.models.join(", ")} · {relativeTime(item.finished_at)}</span>
          </span>
        </span>
        <span className="shrink-0 text-right"><span className="block text-xs font-semibold tabular-nums">{value}</span><span className="text-[10px] text-text-secondary">{compact(item.input_tokens)}/{compact(item.output_tokens)} · 缓存 {compact(item.cached_tokens)}</span></span>
      </button>
      {expanded && (
        <div className="mt-2 rounded-md border border-border bg-surface p-3 text-[10px] text-text-secondary">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <div className="flex flex-wrap items-center gap-3"><span>{relativeTime(item.finished_at)}</span><span>{item.models.join(", ")}</span><span>{item.messages} 条消息</span><span>{formatBytes(item.size_bytes ?? 0)}</span><span className="font-mono">{item.session_id.slice(0, 8)}</span></div>
            <div className="flex items-center gap-3"><span>输入 {compact(item.input_tokens)} · 输出 {compact(item.output_tokens)} · 缓存 {compact(item.cached_tokens)}</span><span className="text-emerald-600">{money(item.cost_usd)}</span><button type="button" onClick={copyResume} className="rounded-md bg-sidebar px-2.5 py-1 text-xs font-medium text-text hover:bg-accent/10">{copied ? "已复制" : "继续"}</button><button type="button" onClick={copyResume} title="复制继续命令" className="rounded-md border border-border px-2 py-1 font-mono text-text hover:bg-sidebar">❯_</button></div>
          </div>
          <div className="mt-3 grid gap-1.5 border-t border-border pt-2">
            <div className="grid grid-cols-[52px_minmax(0,1fr)] gap-2"><span>时间</span><span className="text-text">{item.started_at.slice(0, 16)} – {item.finished_at.slice(0, 16)}</span></div>
            <div className="grid grid-cols-[52px_minmax(0,1fr)_auto] gap-2"><span>文件夹</span><span className="truncate font-mono text-text">{item.cwd || item.project}</span><button type="button" onClick={() => navigator.clipboard?.writeText(item.cwd ?? "")} className="text-accent">复制</button></div>
            <div className="grid grid-cols-[52px_minmax(0,1fr)_auto] gap-2"><span>继续</span><span className="truncate rounded bg-sidebar px-2 py-1 font-mono text-text">{resume}</span><button type="button" onClick={() => navigator.clipboard?.writeText(resume)} className="text-accent">复制</button></div>
            <div className="space-y-1 pt-1">{models.map(([model, tokens]) => <div key={model} className="grid grid-cols-[minmax(0,1fr)_auto] gap-2"><span className="truncate text-text">{model}</span><span className="tabular-nums text-text">{compact(tokens)} · {money(item.model_costs?.[model] ?? 0)}</span></div>)}</div>
            <div className="grid grid-cols-[52px_minmax(0,1fr)] gap-2"><span>文件</span><span className="truncate font-mono">{item.file || "—"}</span></div>
            <div className="flex gap-4 pt-1"><span>用户 {item.user_messages}</span><span>助手 {item.assistant_messages}</span><span>工具调用 {item.tool_calls}</span></div>
          </div>
        </div>
      )}
    </div>
  );
}
