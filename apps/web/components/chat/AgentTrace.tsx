"use client";

import { useMemo, useState } from "react";

import { buildAgentTrace, roundSegments, type TraceSegmentKind } from "@/lib/agent-trace";
import type { UiMessage } from "@/lib/chat-events";
import { formatDateTimeCN } from "@/lib/format-time";

const COLORS: Record<TraceSegmentKind, string> = {
  input: "#94a3b8",
  model: "#6366f1",
  tool: "#f59e0b",
  other: "#cbd5e1",
};

const LABELS: Record<string, { label: string; className: string }> = {
  user: { label: "用户", className: "bg-sky-500/10 text-sky-700" },
  assistant: { label: "助手", className: "bg-indigo-500/10 text-indigo-700" },
  reasoning: { label: "思维", className: "bg-violet-500/10 text-violet-700" },
  tool: { label: "工具", className: "bg-amber-500/10 text-amber-700" },
  approval: { label: "审批", className: "bg-amber-500/10 text-amber-700" },
  error: { label: "错误", className: "bg-red-500/10 text-red-700" },
  stopped: { label: "已停止", className: "bg-slate-500/10 text-slate-700" },
};

function formatDuration(ms: number): string {
  if (ms <= 0) return "—";
  if (ms < 1000) return `${ms}ms`;
  if (ms < 60_000) return `${(ms / 1000).toFixed(1)}s`;
  const minutes = Math.floor(ms / 60_000);
  const seconds = Math.round((ms % 60_000) / 1000);
  return `${minutes}m ${seconds}s`;
}

export function AgentTrace({ messages, busy }: { messages: UiMessage[]; busy: boolean }) {
  const [query, setQuery] = useState("");
  const trace = useMemo(() => buildAgentTrace(messages), [messages]);
  const needle = query.trim().toLowerCase();
  const rounds = needle
    ? trace.rounds.filter((round) =>
        round.messages.some((message) => JSON.stringify(message).toLowerCase().includes(needle))
      )
    : trace.rounds;

  return (
    <div className="flex min-h-0 flex-1 flex-col">
      <div className="shrink-0 border-b border-border px-4 py-2">
        <div className="flex flex-wrap items-center gap-3 text-xs text-text-secondary">
          <span>{trace.rounds.length} 轮</span>
          <span>{trace.assistantMessages} 模型回复</span>
          <span>{trace.toolCalls} 次工具调用</span>
          <span>时长 {formatDuration(trace.durationMs)}</span>
          {busy && <span className="text-indigo-600">运行中…</span>}
          <span className="flex-1" />
          <input
            value={query}
            onChange={(event) => setQuery(event.target.value)}
            placeholder="搜索轨迹"
            className="h-7 w-40 rounded-lg border border-border bg-surface px-2 text-xs"
          />
        </div>

        <div className="mt-3 space-y-1">
          {trace.rounds.map((round) => (
            <div key={round.index} className="flex items-center gap-2">
              <span className="w-10 shrink-0 text-[10px] text-text-secondary">第 {round.index} 轮</span>
              <div className="flex h-3 min-w-0 flex-1 gap-0.5">
                {roundSegments(round).map((segment, index) => (
                  <span
                    key={`${segment.label}-${index}`}
                    title={`${segment.label} · ${formatDuration(segment.duration)}`}
                    className="h-full min-w-1 rounded-[2px]"
                    style={{
                      backgroundColor: COLORS[segment.kind],
                      flexGrow: Math.max(1, segment.duration),
                      flexBasis: 0,
                    }}
                  />
                ))}
              </div>
            </div>
          ))}
        </div>
        <div className="mt-2 flex flex-wrap gap-3 text-[10px] text-text-secondary">
          {(["input", "model", "tool"] as const).map((kind) => (
            <span key={kind} className="flex items-center gap-1">
              <span className="h-2 w-2 rounded-sm" style={{ backgroundColor: COLORS[kind] }} />
              {{ input: "输入", model: "模型", tool: "工具" }[kind]}
            </span>
          ))}
        </div>
      </div>

      <div className="min-h-0 flex-1 overflow-y-auto px-4 py-4">
        {rounds.length === 0 && (
          <p className="text-sm text-text-secondary">还没有可展示的轨迹。</p>
        )}
        <div className="space-y-5">
          {rounds.map((round) => (
            <section key={round.index}>
              <div className="mb-2 flex items-center gap-2 text-xs text-text-secondary">
                <span className="rounded bg-sidebar px-1.5 py-0.5">第 {round.index} 轮</span>
                {round.start !== undefined && <span>{formatDateTimeCN(round.start)}</span>}
                {round.start !== undefined && round.end !== undefined && (
                  <span>· {formatDuration(round.end - round.start)}</span>
                )}
              </div>
              <div className="space-y-1.5">
                {round.messages.map((message) => (
                  <TraceRow key={message.id} message={message} />
                ))}
              </div>
            </section>
          ))}
        </div>
      </div>
    </div>
  );
}

function TraceRow({ message }: { message: UiMessage }) {
  if (message.kind === "suggestions") return null;
  const meta = LABELS[message.kind] ?? { label: message.kind, className: "bg-sidebar text-text-secondary" };
  if (message.kind === "tool") {
    const args = JSON.stringify(message.arguments);
    const result = (message.result ?? "").replace(/\s+/g, " ").trim();
    return (
      <details className="group rounded-lg border border-border bg-surface text-xs">
        <summary className="flex cursor-pointer list-none items-center gap-2 px-2 py-1.5">
          <span className={`shrink-0 rounded px-1.5 py-0.5 ${meta.className}`}>{meta.label}</span>
          <code className="shrink-0 font-mono font-medium">{message.name}</code>
          <span className="min-w-0 flex-1 truncate font-mono text-text-secondary">
            {args.length > 90 ? `${args.slice(0, 90)}…` : args}
            {message.result !== undefined && " → "}
            {result.length > 120 ? `${result.slice(0, 120)}…` : result}
          </span>
          {message.ok === false && <span className="shrink-0 text-red-500">失败</span>}
          {message.result === undefined && <span className="shrink-0 text-amber-600">运行中…</span>}
        </summary>
        <div className="space-y-1 border-t border-border p-2">
          <pre className="max-h-40 overflow-auto whitespace-pre-wrap rounded bg-sidebar p-2 text-[11px] text-text-secondary">
            {JSON.stringify(message.arguments, null, 2)}
          </pre>
          {message.result !== undefined && (
            <pre className="max-h-40 overflow-auto whitespace-pre-wrap rounded bg-sidebar p-2 text-[11px]">
              {message.result}
            </pre>
          )}
        </div>
      </details>
    );
  }
  if (message.kind === "approval") {
    return (
      <div className="grid gap-2 rounded-lg border border-border bg-surface p-2 text-xs sm:grid-cols-[64px_1fr]">
        <span className={`h-fit rounded px-1.5 py-0.5 text-center ${meta.className}`}>{meta.label}</span>
        <div className="min-w-0">
          <code className="font-mono">{message.name}</code>
          <span className="ml-2 text-text-secondary">{message.status}</span>
          <pre className="mt-1 max-h-32 overflow-auto whitespace-pre-wrap rounded bg-sidebar p-2 text-[11px] text-text-secondary">
            {JSON.stringify(message.arguments, null, 2)}
          </pre>
        </div>
      </div>
    );
  }
  if (message.kind === "stopped") {
    return (
      <div className="flex items-center gap-2 text-xs text-text-secondary">
        <span className={`rounded px-1.5 py-0.5 ${meta.className}`}>{meta.label}</span>
        <span>本轮已停止</span>
      </div>
    );
  }
  return (
    <div className="grid gap-2 rounded-lg border border-border bg-surface p-2 text-xs sm:grid-cols-[64px_1fr]">
      <span className={`h-fit rounded px-1.5 py-0.5 text-center ${meta.className}`}>{meta.label}</span>
      <div className="min-w-0">
        <p className="line-clamp-4 whitespace-pre-wrap break-words">{message.content}</p>
        {message.kind === "assistant" && message.usage && (
          <p className="mt-1 text-[10px] text-text-secondary">
            {message.usage.total_tokens ?? 0} tokens
          </p>
        )}
      </div>
    </div>
  );
}
