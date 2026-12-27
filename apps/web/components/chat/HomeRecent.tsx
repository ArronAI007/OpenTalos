"use client";

import Link from "next/link";
import { useEffect } from "react";

import { formatTaskTime } from "@/lib/task-groups";
import { sortTasks } from "@/lib/task-sort";
import { loadTasks, useTasks } from "@/lib/task-store";
import { requestTaskSearch } from "@/lib/task-search-events";

const MAX_RECENT = 4;

export function HomeRecent() {
  const tasks = useTasks();

  useEffect(() => {
    void loadTasks();
  }, []);

  if (tasks === null || tasks.length === 0) return null;
  const now = new Date();
  const recent = sortTasks(tasks).slice(0, MAX_RECENT);

  return (
    <section aria-label="最近对话" className="mx-auto w-full max-w-3xl px-4">
      <div className="mb-2 flex items-center justify-between">
        <p className="text-xs font-medium text-text-secondary">最近任务</p>
        <button
          type="button"
          onClick={requestTaskSearch}
          className="rounded px-1.5 py-0.5 text-xs text-text-secondary hover:bg-sidebar hover:text-text"
        >
          全部
        </button>
      </div>
      <ul className="flex flex-wrap gap-2">
        {recent.map((task) => (
          <li key={task.id} className="max-w-full">
            <Link
              href={`/t/${task.id}`}
              className="flex items-center gap-2 rounded-full border border-border bg-surface px-3 py-1.5 text-sm hover:border-text-secondary"
            >
              <span className="min-w-0 truncate" data-no-i18n={task.title ? true : undefined}>
                {task.title || "（未命名任务）"}
              </span>
              <span className="shrink-0 text-xs text-text-secondary">
                {formatTaskTime(new Date(task.updated_at), now)}
              </span>
            </Link>
          </li>
        ))}
      </ul>
    </section>
  );
}
