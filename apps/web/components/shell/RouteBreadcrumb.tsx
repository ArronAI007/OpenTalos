"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { useEffect, useState } from "react";

import { ChartBarIcon, ServerIcon, SettingsIcon } from "@/components/ui/icons";
import { getTask } from "@/lib/api";
import { breadcrumbForPath } from "@/lib/breadcrumb";
import { useUiMode } from "@/lib/ui-mode";
import { TASK_TITLE_UPDATED_EVENT, type TaskTitleUpdatedDetail } from "@/lib/task-events";

export function RouteBreadcrumb() {
  const pathname = usePathname();
  const taskId = pathname.startsWith("/t/") ? pathname.slice(3) : null;
  const [taskTitle, setTaskTitle] = useState<string | null>(null);
  const uiMode = useUiMode();
  const simple = uiMode === "simple";
  const current = breadcrumbForPath(pathname, taskTitle, uiMode);

  useEffect(() => {
    if (!taskId) return;
    let cancelled = false;
    // eslint-disable-next-line react-hooks/set-state-in-effect
    setTaskTitle(null);
    getTask(taskId)
      .then((task) => {
        if (!cancelled) setTaskTitle(task.title || null);
      })
      .catch(() => {
        if (!cancelled) setTaskTitle(null);
      });
    const onTitleUpdated = (event: Event) => {
      const detail = (event as CustomEvent<TaskTitleUpdatedDetail>).detail;
      if (detail.taskId === taskId) setTaskTitle(detail.title || null);
    };
    window.addEventListener(TASK_TITLE_UPDATED_EVENT, onTitleUpdated);
    return () => {
      cancelled = true;
      window.removeEventListener(TASK_TITLE_UPDATED_EVENT, onTitleUpdated);
    };
  }, [taskId]);

  if (!current) return null;

  return (
    <div className="flex h-11 shrink-0 items-center justify-between border-b border-border px-6">
      <div className="flex min-w-0 items-center gap-2 text-sm">
        <span className="text-text-secondary">{current.section}</span>
        <span className="text-text-secondary">/</span>
        <span
          className="truncate font-medium"
          title={current.label}
          data-no-i18n={taskId && taskTitle ? true : undefined}
        >
          {current.label}
        </span>
      </div>
      <div className="flex items-center gap-1">
        {!simple && (
          <>
            <Link
              href="/billing"
              className="flex items-center gap-1 rounded-lg px-2 py-1.5 text-xs text-text-secondary hover:bg-sidebar hover:text-text"
            >
              <ChartBarIcon width={15} height={15} />
              <span>计费</span>
            </Link>
            <Link
              href="/gateway"
              aria-label="网关状态"
              title="网关状态"
              className="rounded-lg p-1.5 text-text-secondary hover:bg-sidebar hover:text-text"
            >
              <ServerIcon width={15} height={15} />
            </Link>
          </>
        )}
        <Link
          href="/settings"
          aria-label="设置"
          title="设置"
          className="rounded-lg p-1.5 text-text-secondary hover:bg-sidebar hover:text-text"
        >
          <SettingsIcon width={15} height={15} />
        </Link>
      </div>
    </div>
  );
}
