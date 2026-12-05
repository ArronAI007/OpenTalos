"use client";

import { useEffect, useMemo, useState } from "react";

import { ChevronDownIcon, ChevronRightIcon } from "@/components/ui/icons";
import {
  cancelSession,
  getSessionCapabilities,
  listTaskSessions,
  streamSessionEvents,
  updateSessionCapability,
  type AgentSession,
  type CapabilityPolicy,
  type SessionEvent,
  type SessionStatus,
} from "@/lib/session-api";

const STATUS_LABELS: Record<SessionStatus, string> = {
  idle: "空闲",
  running: "运行中",
  waiting_approval: "等待审批",
  tool_running: "工具执行中",
  completed: "已完成",
  failed: "失败",
  cancelled: "已取消",
};

const STATUS_CLASSES: Record<SessionStatus, string> = {
  idle: "border-border text-text-secondary",
  running: "border-emerald-200 bg-emerald-50 text-emerald-700",
  waiting_approval: "border-amber-200 bg-amber-50 text-amber-700",
  tool_running: "border-sky-200 bg-sky-50 text-sky-700",
  completed: "border-border text-text-secondary",
  failed: "border-red-200 bg-red-50 text-red-700",
  cancelled: "border-border text-text-secondary",
};

const EVENT_LABELS: Record<string, string> = {
  "session.started": "Session 开始",
  "session.status_changed": "状态变化",
  "session.completed": "Session 完成",
  "session.failed": "Session 失败",
  "session.cancelled": "Session 取消",
  "session.recovered": "崩溃恢复",
  "turn.started": "开始一轮",
  "turn.completed": "本轮完成",
  "agent.started": "Agent 开始",
  "agent.finished": "Agent 结束",
  "tool.started": "工具开始",
  "tool.finished": "工具完成",
  "tool.denied": "工具被拒绝",
  "approval.requested": "请求审批",
  "approval.resolved": "审批结果",
  "usage.updated": "用量更新",
  "external.stdout": "外部输出",
  "external.stderr": "外部错误",
  "external.exited": "外部退出",
};

export function SessionMonitor({ taskId }: { taskId: string }) {
  const [session, setSession] = useState<AgentSession | null>(null);
  const [events, setEvents] = useState<SessionEvent[]>([]);
  const [capabilities, setCapabilities] = useState<CapabilityPolicy[]>([]);
  const [expanded, setExpanded] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let cancelled = false;
    const load = () => {
      listTaskSessions(taskId)
        .then((sessions) => {
          if (cancelled) return;
          setSession((current) => {
            const next = sessions[0] ?? null;
            if (current?.id === next?.id && current?.status === next?.status) return current;
            return next;
          });
        })
        .catch(() => {
          if (!cancelled) setError("Session 状态加载失败");
        });
    };
    load();
    const timer = window.setInterval(load, 2000);
    return () => {
      cancelled = true;
      window.clearInterval(timer);
    };
  }, [taskId]);

  useEffect(() => {
    if (!session?.id) return;
    const controller = new AbortController();
    let after = 0;
    queueMicrotask(() => {
      setEvents([]);
      setError(null);
      void streamSessionEvents(
        session.id,
        after,
        (event) => {
          after = Math.max(after, event.sequence);
          setEvents((current) => {
            if (current.some((item) => item.sequence === event.sequence)) return current;
            return [...current, event].slice(-100);
          });
        },
        controller.signal
      ).catch((cause) => {
        if (!controller.signal.aborted) {
          setError(cause instanceof Error ? cause.message : "Session 事件流中断");
        }
      });
    });
    return () => controller.abort();
  }, [session?.id]);

  useEffect(() => {
    if (!session?.id) return;
    let cancelled = false;
    getSessionCapabilities(session.id)
      .then((items) => {
        if (!cancelled) setCapabilities(items);
      })
      .catch(() => {
        if (!cancelled) setCapabilities([]);
      });
    return () => {
      cancelled = true;
    };
  }, [session?.id]);

  const toggleCapability = async (item: CapabilityPolicy) => {
    if (!session) return;
    try {
      setCapabilities(
        await updateSessionCapability(session.id, {
          id: item.id,
          enabled: !item.enabled,
        })
      );
    } catch {
      setError("能力策略更新失败");
    }
  };

  const visibleEvents = useMemo(() => events.slice(-30).reverse(), [events]);
  if (!session) return null;

  const totals = session.usage.totals;
  const statusClass = STATUS_CLASSES[session.status];

  return (
    <div className="mx-auto w-full max-w-3xl px-4 pt-2">
      <div className="rounded-lg border border-border bg-surface">
        <div className="flex flex-wrap items-center gap-2 px-3 py-2">
          <button
            type="button"
            onClick={() => setExpanded((value) => !value)}
            className="flex min-w-0 flex-1 items-center gap-2 text-left"
            aria-expanded={expanded}
          >
            {expanded ? (
              <ChevronDownIcon width={14} height={14} className="text-text-secondary" />
            ) : (
              <ChevronRightIcon width={14} height={14} className="text-text-secondary" />
            )}
            <span className="text-xs font-medium">Session</span>
            <span className={`rounded-full border px-2 py-0.5 text-[11px] ${statusClass}`}>
              {STATUS_LABELS[session.status]}
            </span>
            <span className="truncate text-xs text-text-secondary">
              {formatNumber(totals.total_tokens)} tokens ·{" "}
              {formatMoney(totals.cost_usd, session.usage.currency)}
            </span>
          </button>
          {!["completed", "failed", "cancelled"].includes(session.status) && (
            <button
              type="button"
              onClick={() => void cancelSession(session.id)}
              className="rounded-md border border-border px-2 py-1 text-[11px] text-text-secondary hover:bg-sidebar hover:text-text"
            >
              取消
            </button>
          )}
        </div>

        {expanded && (
          <div className="border-t border-border px-3 py-3">
            <div className="grid grid-cols-2 gap-2 text-xs sm:grid-cols-4">
              <Metric label="输入" value={formatNumber(totals.input_tokens)} />
              <Metric label="输出" value={formatNumber(totals.output_tokens)} />
              <Metric label="缓存" value={formatNumber(totals.cached_tokens)} />
              <Metric label="推理" value={formatNumber(totals.reasoning_tokens)} />
            </div>
            {capabilities.length > 0 && (
              <div className="mt-3 border-t border-border pt-3">
                <p className="mb-2 text-xs font-medium">能力开关</p>
                <div className="grid gap-1 sm:grid-cols-2">
                  {capabilities.map((item) => (
                    <label
                      key={item.id}
                      className="flex items-center gap-2 rounded px-1 py-1 text-xs hover:bg-sidebar"
                    >
                      <input
                        type="checkbox"
                        checked={item.enabled}
                        disabled={["completed", "failed", "cancelled"].includes(
                          session.status
                        )}
                        onChange={() => void toggleCapability(item)}
                      />
                      <span className="font-mono">{item.id}</span>
                      <span className="text-text-secondary">{item.risk ?? ""}</span>
                    </label>
                  ))}
                </div>
              </div>
            )}
            {session.error && (
              <p className="mt-2 text-xs text-red-500">{session.error}</p>
            )}
            {error && <p className="mt-2 text-xs text-red-500">{error}</p>}
            <div className="mt-3 max-h-56 space-y-1 overflow-y-auto">
              {visibleEvents.length === 0 ? (
                <p className="py-2 text-xs text-text-secondary">还没有 Session 事件。</p>
              ) : (
                visibleEvents.map((event) => (
                  <div
                    key={event.id}
                    className="flex items-start gap-2 rounded px-1 py-1 text-xs hover:bg-sidebar"
                  >
                    <span className="w-36 shrink-0 font-mono text-[10px] text-text-secondary">
                      {formatTime(event.created_at)}
                    </span>
                    <span className="min-w-0 flex-1">
                      {EVENT_LABELS[event.type] ?? event.type}
                      {eventLabelDetail(event) && (
                        <span className="text-text-secondary"> · {eventLabelDetail(event)}</span>
                      )}
                    </span>
                    <span className="font-mono text-[10px] text-text-secondary">
                      #{event.sequence}
                    </span>
                  </div>
                ))
              )}
            </div>
          </div>
        )}
      </div>
    </div>
  );
}

function eventLabelDetail(event: SessionEvent): string | null {
  const name = event.payload.name;
  if (typeof name === "string" && name) return name;
  const status = event.payload.status;
  if (typeof status === "string" && status) return status;
  return null;
}

function Metric({ label, value }: { label: string; value: string }) {
  return (
    <div>
      <p className="text-text-secondary">{label}</p>
      <p className="mt-0.5 tabular-nums">{value}</p>
    </div>
  );
}

function formatNumber(value: number): string {
  return new Intl.NumberFormat("zh-CN", { notation: "compact" }).format(value);
}

function formatMoney(value: number, currency: string): string {
  return `${currency || "USD"} ${value.toFixed(4)}`;
}

function formatTime(value: string): string {
  const date = new Date(`${value}Z`);
  if (Number.isNaN(date.getTime())) return value;
  return date.toLocaleTimeString("zh-CN", { hour12: false });
}
