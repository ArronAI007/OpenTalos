"use client";

import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { useEffect, useRef, useState } from "react";
import {
  createProject,
  deleteTask,
  listProjects,
  listTasks,
  updateTask,
  type Project,
  type Task,
  type TaskPatch,
} from "@/lib/api";
import { copyText } from "@/lib/clipboard";
import { isNavigationItemActive } from "@/lib/navigation";
import { formatTaskTime } from "@/lib/task-groups";
import { sortTasks } from "@/lib/task-sort";
import { TASK_TITLE_UPDATED_EVENT, type TaskTitleUpdatedDetail } from "@/lib/task-events";
import {
  loadTasks,
  removeTask,
  updateTask as updateStoredTask,
  updateTaskTitle,
  useTasks,
} from "@/lib/task-store";
import {
  BrainIcon,
  ChartBarIcon,
  ChevronDownIcon,
  ChevronRightIcon,
  ClockIcon,
  LayoutGridIcon,
  LibraryIcon,
  MessageCircleIcon,
  MessageSquareIcon,
  PinIcon,
  SearchIcon,
  SettingsIcon,
  SparklesIcon,
  StarIcon,
  TelescopeIcon,
  TerminalIcon,
} from "@/components/ui/icons";
import { LogoMark } from "./Logo";
import { TaskListMenu } from "./TaskListMenu";
import { ArchivedSection } from "./ArchivedSection";

interface SidebarRailProps {
  onExpand: () => void;
  onOpenSearch: () => void;
  className?: string;
}

export function SidebarRail({ onExpand, onOpenSearch, className }: SidebarRailProps) {
  const pathname = usePathname();
  const iconBtn = "rounded-lg p-1.5 text-text-secondary hover:bg-surface hover:text-text";
  const navCls = (href: string) =>
    isNavigationItemActive(pathname, href)
      ? "rounded-lg bg-surface p-1.5 text-text"
      : iconBtn;
  const links: Array<{ href: string; label: string; icon: React.ReactNode }> = [
    { href: "/", label: "新建任务", icon: <MessageCircleIcon /> },
    { href: "/agents", label: "助理", icon: <TerminalIcon /> },
    { href: "/experts", label: "专家·技能·连接器", icon: <SparklesIcon /> },
    { href: "/knowledge", label: "知识库", icon: <BrainIcon /> },
    { href: "/projects", label: "项目与文件", icon: <LibraryIcon /> },
    { href: "/deepresearch", label: "深度研究", icon: <TelescopeIcon /> },
    { href: "/conversations", label: "历史会话", icon: <MessageSquareIcon /> },
    { href: "/resources", label: "资源库", icon: <LayoutGridIcon /> },
    { href: "/providers", label: "模型与供应商", icon: <TerminalIcon /> },
    { href: "/gateway", label: "本地网关", icon: <LayoutGridIcon /> },
    { href: "/routing", label: "路由", icon: <LayoutGridIcon /> },
    { href: "/usage", label: "用量与成本", icon: <ChartBarIcon /> },
    { href: "/eval", label: "评估中心", icon: <ChartBarIcon /> },
  ];
  return (
    <nav
      aria-label="主导航"
      className={`flex w-14 shrink-0 flex-col items-center gap-1 overflow-y-auto border-r border-border bg-sidebar p-2 ${className ?? ""}`}
    >
      <button type="button" aria-label="打开侧栏" title="打开侧栏" onClick={onExpand} className={iconBtn}>
        <LogoMark />
      </button>
      <button type="button" aria-label="搜索任务" title="搜索任务" onClick={onOpenSearch} className={iconBtn}>
        <SearchIcon />
      </button>
      {links.map((link) => (
        <Link key={link.href} href={link.href} aria-label={link.label} title={link.label} className={navCls(link.href)}>
          {link.icon}
        </Link>
      ))}
      <div className="my-1 h-px w-8 shrink-0 bg-border" />
      <Link href="/settings" aria-label="设置" title="设置" className={navCls("/settings")}>
        <SettingsIcon />
      </Link>
    </nav>
  );
}

function ConfirmDeleteTaskDialog({
  open,
  taskTitle,
  onCancel,
  onConfirm,
}: {
  open: boolean;
  taskTitle: string;
  onCancel: () => void;
  onConfirm: () => void;
}) {
  useEffect(() => {
    if (!open) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.isComposing) return;
      if (e.key === "Escape") onCancel();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [open, onCancel]);

  if (!open) return null;

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center px-4">
      <div className="absolute inset-0 bg-black/50" onClick={onCancel} aria-hidden="true" />
      <div role="alertdialog" aria-modal="true" className="relative z-10 w-full max-w-sm rounded-2xl bg-surface p-5 shadow-2xl">
        <h2 className="text-sm font-semibold">删除任务“{taskTitle}”？</h2>
        <p className="mt-1.5 text-sm text-text-secondary">此操作不可撤销。</p>
        <div className="mt-4 flex justify-end gap-2">
          <button type="button" autoFocus onClick={onCancel} className="rounded-lg border border-border px-3 py-1.5 text-sm hover:bg-sidebar">
            取消
          </button>
          <button type="button" onClick={onConfirm} className="rounded-lg bg-red-500 px-3 py-1.5 text-sm text-white hover:bg-red-600">
            删除
          </button>
        </div>
      </div>
    </div>
  );
}

export function TaskList() {
  const tasks = useTasks() ?? [];
  const [projects, setProjects] = useState<Project[]>([]);
  const [openMenuId, setOpenMenuId] = useState<string | null>(null);
  const [editingId, setEditingId] = useState<string | null>(null);
  const [editValue, setEditValue] = useState("");
  const [editError, setEditError] = useState<string | null>(null);
  const [recentOpen, setRecentOpen] = useState(true);
  const [archOpen, setArchOpen] = useState(false);
  const [archived, setArchived] = useState<Task[] | null>(null);
  const [pendingDelete, setPendingDelete] = useState<{ task: Task; archived: boolean } | null>(null);
  const committingRef = useRef(false);
  const pathname = usePathname();
  const router = useRouter();

  useEffect(() => {
    // eslint-disable-next-line react-hooks/set-state-in-effect
    setRecentOpen(localStorage.getItem("opentalos.sidebarRecent") !== "0");
    if (localStorage.getItem("opentalos.sidebarArchived") === "1") {
      setArchOpen(true);
      void listTasks({ archived: true }).then(setArchived).catch(() => undefined);
    }
  }, []);

  useEffect(() => {
    void loadTasks(true);
    void listProjects().then(setProjects).catch(() => undefined);
  }, [pathname]);

  useEffect(() => {
    const onTitleUpdated = (e: Event) => {
      const { taskId, title } = (e as CustomEvent<TaskTitleUpdatedDetail>).detail;
      updateTaskTitle(taskId, title);
    };
    window.addEventListener(TASK_TITLE_UPDATED_EVENT, onTitleUpdated);
    return () => window.removeEventListener(TASK_TITLE_UPDATED_EVENT, onTitleUpdated);
  }, []);

  useEffect(() => {
    if (openMenuId === null) return;
    const onDown = (e: MouseEvent) => {
      const target = e.target as HTMLElement | null;
      if (target && !target.closest(`[data-task-row="${openMenuId}"], [data-task-menu="${openMenuId}"]`)) {
        setOpenMenuId(null);
      }
    };
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") setOpenMenuId(null);
    };
    document.addEventListener("mousedown", onDown);
    document.addEventListener("keydown", onKey);
    return () => {
      document.removeEventListener("mousedown", onDown);
      document.removeEventListener("keydown", onKey);
    };
  }, [openMenuId]);

  const handleDelete = async (taskId: string) => {
    await deleteTask(taskId);
    removeTask(taskId);
    if (pathname === `/t/${taskId}`) router.push("/");
  };

  const handleToggleFlag = async (task: Task, key: "pinned" | "starred") => {
    try {
      const updated = await updateTask(task.id, { [key]: !task[key] } as TaskPatch);
      updateStoredTask(updated);
    } catch {
      // 保持与其他任务操作一致的静默失败
    }
  };

  const refreshArchived = () => {
    void listTasks({ archived: true }).then(setArchived).catch(() => undefined);
  };

  const handleArchive = async (task: Task) => {
    try {
      await updateTask(task.id, { archived: true });
      removeTask(task.id);
      if (archOpen) refreshArchived();
    } catch {
      // 保持静默失败
    }
  };

  const handleRestore = async (task: Task) => {
    try {
      await updateTask(task.id, { archived: false });
      await loadTasks(true);
      setArchived((prev) => (prev ? prev.filter((t) => t.id !== task.id) : prev));
    } catch {
      // 保持静默失败
    }
  };

  const handleMoveToProject = async (task: Task, projectId: string | null) => {
    try {
      const updated = await updateTask(task.id, { project_id: projectId });
      updateStoredTask(updated);
    } catch {
      // 保持静默失败
    }
  };

  const handleCreateProjectAndMove = async (task: Task, name: string) => {
    try {
      const project = await createProject(name);
      const updated = await updateTask(task.id, { project_id: project.id });
      setProjects((prev) => [project, ...prev]);
      updateStoredTask(updated);
    } catch {
      // 保持静默失败
    }
  };

  const handleDeleteArchived = async (task: Task) => {
    await deleteTask(task.id);
    setArchived((prev) => (prev ? prev.filter((t) => t.id !== task.id) : prev));
    if (pathname === `/t/${task.id}`) router.push("/");
  };

  const toggleArchivedSection = () => {
    const next = !archOpen;
    if (next) refreshArchived();
    setArchOpen(next);
    localStorage.setItem("opentalos.sidebarArchived", next ? "1" : "0");
  };

  const startEdit = (task: Task) => {
    setEditingId(task.id);
    setEditValue(task.title);
    setEditError(null);
    committingRef.current = false;
  };

  const cancelEdit = () => {
    setEditingId(null);
    setEditError(null);
  };

  const commitEdit = async (task: Task) => {
    if (committingRef.current) return;
    const trimmed = editValue.trim();
    if (!trimmed) {
      cancelEdit();
      return;
    }
    committingRef.current = true;
    try {
      const updated = await updateTask(task.id, { title: trimmed });
      updateStoredTask(updated);
      setEditingId(null);
    } catch {
      setEditError("重命名失败，请重试");
      setEditValue(task.title);
    } finally {
      committingRef.current = false;
    }
  };

  const recentActive = pathname.startsWith("/t/");
  const showRecent = recentOpen || recentActive;

  const toggleRecent = () => {
    const next = !recentOpen;
    setRecentOpen(next);
    localStorage.setItem("opentalos.sidebarRecent", next ? "1" : "0");
  };

  const renderTaskRow = (task: Task) => {
    const active = pathname === `/t/${task.id}`;
    const editing = editingId === task.id;
    return (
      <li key={task.id} className="group relative" data-task-row={task.id}>
        {editing ? (
          <div className="px-3 py-2">
            <input
              value={editValue}
              onChange={(e) => setEditValue(e.target.value)}
              onBlur={() => void commitEdit(task)}
              onKeyDown={(e) => {
                if (e.nativeEvent.isComposing) return;
                if (e.key === "Enter") {
                  e.preventDefault();
                  void commitEdit(task);
                } else if (e.key === "Escape") {
                  cancelEdit();
                }
              }}
              autoFocus
              onFocus={(e) => e.target.select()}
              aria-label="重命名任务"
              className="w-full rounded border border-border bg-surface px-2 py-1 text-sm outline-none focus:border-accent"
            />
            {editError && <p className="mt-1 text-xs text-red-500">{editError}</p>}
          </div>
        ) : (
          <>
            <Link
              href={`/t/${task.id}`}
              className={`flex items-center justify-between gap-2 rounded-lg py-2 pl-3 pr-3 text-[13px] hover:bg-surface ${
                active ? "bg-surface font-medium" : ""
              }`}
            >
              <span className="flex min-w-0 items-center gap-1.5">
                {task.pinned && <PinIcon width={12} height={12} className="shrink-0 text-text-secondary" />}
                {task.starred && <StarIcon width={12} height={12} className="shrink-0 text-text-secondary" />}
                <span className="truncate" data-no-i18n={task.title ? true : undefined}>
                  {task.title || "（未命名任务）"}
                </span>
              </span>
              <span className="shrink-0 text-[11px] text-text-secondary group-hover:hidden">
                {formatTaskTime(new Date(task.updated_at), new Date())}
              </span>
            </Link>
            <button
              type="button"
              aria-label="更多选项"
              aria-haspopup="menu"
              aria-expanded={openMenuId === task.id}
              onClick={() => setOpenMenuId(openMenuId === task.id ? null : task.id)}
              className="absolute right-2 top-1.5 hidden rounded px-1.5 text-text-secondary hover:bg-sidebar hover:text-text group-hover:block group-focus-within:block focus-visible:block"
            >
              ⋯
            </button>
            {openMenuId === task.id && (
              <TaskListMenu
                task={task}
                projects={projects}
                onShare={() => copyText(`${window.location.origin}/t/${task.id}`)}
                onClose={() => setOpenMenuId(null)}
                onRename={() => {
                  setOpenMenuId(null);
                  startEdit(task);
                }}
                onOpenInNewTab={() => {
                  window.open(`/t/${task.id}`, "_blank", "noopener,noreferrer");
                  setOpenMenuId(null);
                }}
                onTogglePin={() => {
                  setOpenMenuId(null);
                  void handleToggleFlag(task, "pinned");
                }}
                onToggleStar={() => {
                  setOpenMenuId(null);
                  void handleToggleFlag(task, "starred");
                }}
                onMoveToProject={(projectId) => {
                  setOpenMenuId(null);
                  void handleMoveToProject(task, projectId);
                }}
                onCreateProjectAndMove={(name) => {
                  setOpenMenuId(null);
                  void handleCreateProjectAndMove(task, name);
                }}
                onArchive={() => {
                  setOpenMenuId(null);
                  void handleArchive(task);
                }}
                onDelete={() => {
                  setOpenMenuId(null);
                  setPendingDelete({ task, archived: false });
                }}
              />
            )}
          </>
        )}
      </li>
    );
  };

  return (
    <section aria-label="任务历史" className="flex min-h-0 flex-1 flex-col border-t border-border/60 pt-2">
      <div className="flex shrink-0 items-center justify-between px-3 py-2">
        <button
          type="button"
          onClick={toggleRecent}
          aria-expanded={showRecent}
          className="flex items-center gap-1.5 text-sm font-normal text-text-secondary hover:text-text"
        >
          {showRecent ? <ChevronDownIcon width={13} height={13} /> : <ChevronRightIcon width={13} height={13} />}
          <ClockIcon width={14} height={14} />
          最近
        </button>
      </div>
      {showRecent && (
        <div className="min-h-0 flex-1 overflow-y-auto">
          {sortTasks(tasks).length === 0 ? (
            <p className="px-3 py-2 text-xs text-text-secondary">还没有任务。</p>
          ) : (
            <ul>{sortTasks(tasks).map(renderTaskRow)}</ul>
          )}
          <ArchivedSection
            expanded={archOpen}
            tasks={archived}
            onToggle={toggleArchivedSection}
            onRestore={(task) => void handleRestore(task)}
            onDelete={(task) => setPendingDelete({ task, archived: true })}
          />
        </div>
      )}
      <ConfirmDeleteTaskDialog
        open={pendingDelete !== null}
        taskTitle={pendingDelete?.task.title || "（未命名任务）"}
        onCancel={() => setPendingDelete(null)}
        onConfirm={() => {
          const pending = pendingDelete;
          setPendingDelete(null);
          if (!pending) return;
          if (pending.archived) void handleDeleteArchived(pending.task);
          else void handleDelete(pending.task.id);
        }}
      />
    </section>
  );
}
