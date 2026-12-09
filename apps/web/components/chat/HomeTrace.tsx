"use client";

import { useEffect, useState } from "react";

import { listMessages, listTasks, type StoredMessage, type Task } from "@/lib/api";
import type { UiMessage } from "@/lib/chat-events";
import { AgentTrace } from "@/components/chat/AgentTrace";
import { RunsPanel } from "@/components/runs/RunsPanel";

function toUiMessages(rows: StoredMessage[]): UiMessage[] {
  const messages: UiMessage[] = [];
  for (const row of rows) {
    if (row.kind === "summary") continue;
    if (row.kind === "stopped") {
      messages.push({ id: `row-${row.id}`, kind: "stopped" });
      continue;
    }
    if (row.kind === "tool") {
      try {
        const parsed = JSON.parse(row.content) as {
          name: string;
          arguments: Record<string, unknown>;
          result?: string;
          ok?: boolean;
        };
        messages.push({ id: `row-${row.id}`, kind: "tool", ...parsed, at: Date.parse(row.created_at) });
      } catch {
        // ignore broken tool rows
      }
      continue;
    }
    if (row.kind === "user" || row.kind === "assistant") {
      messages.push({
        id: `row-${row.id}`,
        kind: row.kind,
        content: row.content,
        completedAt: Date.parse(row.created_at),
      });
    }
  }
  return messages;
}

export function HomeTrace() {
  const [tasks, setTasks] = useState<Task[]>([]);
  const [taskId, setTaskId] = useState<string>("");
  const [messages, setMessages] = useState<UiMessage[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [mode, setMode] = useState<"trace" | "runs">(
    () =>
      typeof window !== "undefined" &&
      new URLSearchParams(window.location.search).get("tab") === "runs"
        ? "runs"
        : "trace"
  );

  useEffect(() => {
    listTasks()
      .then((items) => {
        setTasks(items);
        const preferred = items.find((item) => item.title.trim()) ?? items[0];
        setTaskId((current) => current || preferred?.id || "");
      })
      .catch(() => setError("无法加载任务列表"));
  }, []);

  useEffect(() => {
    if (!taskId) {
      // eslint-disable-next-line react-hooks/set-state-in-effect
      setMessages([]);
      return;
    }
    listMessages(taskId)
      .then((rows) => setMessages(toUiMessages(rows)))
      .catch(() => setError("无法加载该任务的轨迹"));
  }, [taskId]);

  return (
    <div className="flex min-h-0 flex-1 flex-col">
      <div className="flex shrink-0 flex-wrap items-center gap-2 border-b border-border px-4 py-2 text-sm">
        <div className="flex rounded-lg border border-border p-0.5">
          {(["trace", "runs"] as const).map((item) => (
            <button
              key={item}
              type="button"
              onClick={() => setMode(item)}
              aria-pressed={mode === item}
              className={`rounded px-2 py-0.5 text-xs ${mode === item ? "bg-sidebar text-text" : "text-text-secondary hover:text-text"}`}
            >
              {item === "trace" ? "任务轨迹" : "运行记录"}
            </button>
          ))}
        </div>
        {mode === "trace" && (
        <>
        <span className="text-text-secondary">任务</span>
        <select
          value={taskId}
          onChange={(event) => setTaskId(event.target.value)}
          className="max-w-md rounded-lg border border-border bg-surface px-2 py-1 text-sm"
        >
          {tasks.map((task) => (
            <option key={task.id} value={task.id} data-no-i18n={task.title ? true : undefined}>
              {task.title || "未命名任务"}
            </option>
          ))}
        </select>
        {error && <span className="text-xs text-red-500">{error}</span>}
        </>
        )}
      </div>
      {mode === "runs" ? (
        <div className="min-h-0 flex-1 overflow-y-auto">
          <RunsPanel />
        </div>
      ) : tasks.length === 0 && !error ? (
        <div className="flex flex-1 items-center justify-center text-sm text-text-secondary">
          还没有任务；发送一条消息后即可查看轨迹。
        </div>
      ) : (
        <AgentTrace messages={messages} busy={false} />
      )}
    </div>
  );
}
