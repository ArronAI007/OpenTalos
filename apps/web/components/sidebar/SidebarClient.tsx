"use client";

import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { useEffect, useRef, useState } from "react";
import { createProject, deleteTask, listProjects, listTasks, updateTask, type Project, type Task, type TaskPatch } from "@/lib/api";
import { copyText } from "@/lib/clipboard";
import { isNavigationItemActive } from "@/lib/navigation";
import { partitionTasks, visibleUngrouped } from "@/lib/task-projects";
import { formatTaskTime } from "@/lib/task-groups";
import { sortTasks } from "@/lib/task-sort";
import { TASK_TITLE_UPDATED_EVENT, type TaskTitleUpdatedDetail } from "@/lib/task-events";
import { requestTaskSearch } from "@/lib/task-search-events";
import {
  loadTasks,
  removeTask,
  updateTask as updateStoredTask,
  updateTaskTitle,
  useTasks,
} from "@/lib/task-store";
import { BrainIcon, ChartBarIcon, ChevronDownIcon, ChevronRightIcon, ClockIcon, LibraryIcon, MessageCircleIcon, MessageSquareIcon, PinIcon, SearchIcon, SettingsIcon, StarIcon, TelescopeIcon, TerminalIcon } from "@/components/ui/icons";
import type { UiMode } from "@/lib/ui-mode";
import { SparklesIcon } from "@/components/ui/icons";
import { LogoMark } from "./Logo";
import { TaskListMenu } from "./TaskListMenu";
import { ArchivedSection } from "./ArchivedSection";
import { ProjectFolder } from "./ProjectFolder";

interface SidebarRailProps {
  onExpand: () => void;
  onOpenSearch: () => void;
  className?: string;
  uiMode?: UiMode;
}

export function SidebarRail({ onExpand, onOpenSearch, className, uiMode = "advanced" }: SidebarRailProps) {
  const pathname = usePathname();
  const iconBtn = "rounded-lg p-1.5 text-text-secondary hover:bg-surface hover:text-text";
  const navCls = (href: string) =>
    isNavigationItemActive(pathname, href)
      ? "rounded-lg bg-surface p-1.5 text-text"
      : iconBtn;
  return (
    <nav aria-label="主导航" className={`flex w-14 shrink-0 flex-col items-center gap-1 overflow-y-auto border-r border-border bg-sidebar p-2 ${className ?? ""}`}>
      <button type="button" aria-label="打开侧栏" title="打开侧栏" onClick={onExpand} className={iconBtn}>
        <LogoMark />
      </button>
      <button type="button" aria-label="搜索任务" title="搜索任务" onClick={onOpenSearch} className={iconBtn}>
        <SearchIcon />
      </button>
      {uiMode === "simple" ? (
        <>
          <Link href="/" aria-label="新建任务" title="新建任务" className={navCls("/")}>
            <MessageCircleIcon />
          </Link>
          <Link href="/agents" aria-label="助理" title="助理" className={navCls("/agents")}>
            <TerminalIcon />
          </Link>
          <Link href="/conversations" aria-label="历史会话" title="历史会话" className={navCls("/conversations")}>
            <MessageSquareIcon />
          </Link>
          <Link href="/deepresearch" aria-label="深度研究" title="深度研究" className={navCls("/deepresearch")}>
            <TelescopeIcon />
          </Link>
          <Link href="/skills" aria-label="专家·技能·连接器" title="专家·技能·连接器" className={navCls("/skills")}>
            <SparklesIcon />
          </Link>
          <Link href="/projects" aria-label="项目与文件" title="项目与文件" className={navCls("/projects")}>
            <LibraryIcon />
          </Link>
          <Link href="/knowledge" aria-label="知识库" title="知识库" className={navCls("/knowledge")}>
            <BrainIcon />
          </Link>
        </>
      ) : (
        <>
          <Link href="/" aria-label="对话" title="对话" className={navCls("/")}>
            <MessageCircleIcon />
          </Link>
          <Link href="/agents" aria-label="Agent" title="Agent" className={navCls("/agents")}>
            <TerminalIcon />
          </Link>
          <Link href="/conversations" aria-label="本机会话" title="本机会话" className={navCls("/conversations")}>
            <MessageSquareIcon />
          </Link>
          <Link href="/resources" aria-label="资源库" title="资源库" className={navCls("/resources")}>
            <LibraryIcon />
          </Link>
          <div className="my-1 h-px w-8 shrink-0 bg-border" />
          <Link href="/deepresearch" aria-label="DeepResearch" title="DeepResearch" className={navCls("/deepresearch")}>
            <TelescopeIcon />
          </Link>
          <Link href="/eval" aria-label="评估中心" title="评估中心" className={navCls("/eval")}>
            <ChartBarIcon />
          </Link>
          <div className="my-1 h-px w-8 shrink-0 bg-border" />
          <Link href="/usage" aria-label="用量" title="用量" className={navCls("/usage")}>
            <ChartBarIcon />
          </Link>
          <Link href="/billing" aria-label="计费" title="计费" className={navCls("/billing")}>
            <ChartBarIcon />
          </Link>
          <div className="my-1 h-px w-8 shrink-0 bg-border" />
        </>
      )}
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

export function TaskList({ simple = false }: { simple?: boolean } = {}) {
  const tasks = useTasks() ?? [];
  const [projects, setProjects] = useState<Project[]>([]);
  const [openMenuId, setOpenMenuId] = useState<string | null>(null);
  const [editingId, setEditingId] = useState<string | null>(null);
  const [editValue, setEditValue] = useState("");
  const [editError, setEditError] = useState<string | null>(null);
  const [recentOpen, setRecentOpen] = useState(true);
  const [archOpen, setArchOpen] = useState(false);
  const [archived, setArchived] = useState<Task[] | null>(null); // null = 归档区尚未拉取
  const [showProjects, setShowProjects] = useState(true);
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
    const apply = () => {
      setShowProjects(localStorage.getItem("opentalos.showProjects") !== "0");
    };
    apply();
    window.addEventListener("opentalos-settings-changed", apply);
    return () => window.removeEventListener("opentalos-settings-changed", apply);
  }, []);

  useEffect(() => {
    void loadTasks(true);
    void listProjects().then(setProjects).catch(() => undefined);
  }, [pathname]); // 路由变化（新建/删除导航）触发刷新

  // 标题生成是异步的、在当前任务页停留期间才会到达——不会触发上面那个 pathname 刷新，
  // 用跨组件事件直接更新本地状态，不用整份重新拉取。
  useEffect(() => {
    const onTitleUpdated = (e: Event) => {
      const { taskId, title } = (e as CustomEvent<TaskTitleUpdatedDetail>).detail;
      updateTaskTitle(taskId, title);
    };
    window.addEventListener(TASK_TITLE_UPDATED_EVENT, onTitleUpdated);
    return () => window.removeEventListener(TASK_TITLE_UPDATED_EVENT, onTitleUpdated);
  }, []);

  // 点击菜单外或 Esc 关闭当前唯一打开的菜单。
  useEffect(() => {
    if (openMenuId === null) return;
    const onDown = (e: MouseEvent) => {
      const target = e.target as HTMLElement | null;
      // 菜单已 portal 到 body，不再是行的后代：两个选择器都要算"内部"。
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

  // 固定/收藏翻转：两件同构逻辑按 key 复用。用接口返回的任务本地 patch 并按 sortTasks 重排，不重拉列表。
  const handleToggleFlag = async (task: Task, key: "pinned" | "starred") => {
    try {
      // 计算属性键被 TS 推断为 string，对不上 TaskPatch 的具名字段，单行断言收窄。
      const updated = await updateTask(task.id, { [key]: !task[key] } as TaskPatch);
      updateStoredTask(updated);
    } catch {
      // 与项目现状一致：不引入错误 UI 体系
    }
  };

  const refreshArchived = () => {
    void listTasks({ archived: true }).then(setArchived).catch(() => undefined);
  };

  // 归档语义与固定/收藏不同：成功后任务从主列表消失而非原地重排；归档区已展开则同步刷新。
  const handleArchive = async (task: Task) => {
    try {
      await updateTask(task.id, { archived: true });
      removeTask(task.id);
      if (archOpen) refreshArchived();
    } catch {
      // 与项目现状一致：不引入错误 UI 体系
    }
  };

  // 恢复：从归档列表本地移除，主列表整体重拉（update 会刷新 updated_at，重拉最省事且保序）。
  // 两个请求都成功后才落状态，避免半途失败造成两端列表不一致。
  const handleRestore = async (task: Task) => {
    try {
      await updateTask(task.id, { archived: false });
      await loadTasks(true);
      setArchived((prev) => (prev ? prev.filter((t) => t.id !== task.id) : prev));
    } catch {
      // 与项目现状一致：不引入错误 UI 体系
    }
  };

  // 移动到项目 / 移出项目（projectId=null）：成功后本地 patch project_id 即可
  // —— partitionTasks 在渲染期重算分组与组内排序，不重拉整个列表。
  const handleMoveToProject = async (task: Task, projectId: string | null) => {
    try {
      const updated = await updateTask(task.id, { project_id: projectId });
      updateStoredTask(updated);
    } catch {
      // 与项目现状一致：不引入错误 UI 体系
    }
  };

  // 新建项目并移入任务：先建项目再 PATCH 任务，两步都成功才落状态（对齐 handleRestore 的双请求语义）。
  const handleCreateProjectAndMove = async (task: Task, name: string) => {
    try {
      const project = await createProject(name);
      const updated = await updateTask(task.id, { project_id: project.id });
      setProjects((prev) => [project, ...prev]); // list_projects 为 created_at 降序，新项目插最前
      updateStoredTask(updated);
    } catch {
      // 与项目现状一致：不引入错误 UI 体系
    }
  };

  const handleDeleteArchived = async (task: Task) => {
    await deleteTask(task.id);
    setArchived((prev) => (prev ? prev.filter((t) => t.id !== task.id) : prev));
    if (pathname === `/t/${task.id}`) router.push("/");
  };

  const toggleArchivedSection = () => {
    const next = !archOpen;
    if (next) refreshArchived(); // 首次及每次展开都拉取最新归档列表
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
    if (committingRef.current) return; // 防 Enter 提交后 blur 二次触发
    const trimmed = editValue.trim();
    if (!trimmed) {
      cancelEdit(); // 空标题前端先挡，不提交
      return;
    }
    committingRef.current = true;
    try {
      const updated = await updateTask(task.id, { title: trimmed });
      updateStoredTask(updated);
      setEditingId(null);
    } catch {
      setEditError("重命名失败，请重试");
      setEditValue(task.title); // 回退原值
    } finally {
      committingRef.current = false;
    }
  };

  // 分组渲染：未归组列表保持原三级排序行为；项目文件夹排在未归组列表之后、已归档区之前，
  // 组内各自三级排序。行结构在主列表与文件夹内完全同源——同一 renderTaskRow 渲染。
  // 找不到项目元数据的桶（projects 拉取失败或引用漂移）并入未归组展示，避免任务静默消失。
  const { ungrouped, byProject } = partitionTasks(tasks);
  const visible = visibleUngrouped(ungrouped, byProject, projects);

  const recentActive = pathname.startsWith("/t/");
  const showRecent = recentOpen || recentActive;

  const renderSimpleTaskRow = (task: Task) => {
    const active = pathname === `/t/${task.id}`;
    return (
      <li key={task.id} className="group relative" data-task-row={task.id}>
        <Link
          href={`/t/${task.id}`}
          className={`flex items-center justify-between gap-2 rounded-lg py-2 pl-3 pr-3 text-[13px] hover:bg-surface ${
            active ? "bg-surface font-medium" : ""
          }`}
        >
          <span className="truncate" data-no-i18n={task.title ? true : undefined}>
            {task.title || "（未命名任务）"}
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
      </li>
    );
  };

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
                if (e.nativeEvent.isComposing) return; // IME 候选窗激活时 Enter/Esc 仅作用于输入法，不提交/取消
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
            {/* 必须用 Link：裸 <a> 会整页刷新（重载全部 JS、重挂整个应用），切换任务因此明显变慢 */}
            <Link
              href={`/t/${task.id}`}
              // pr-8（而非 px-3 两侧统一）：右侧要给悬浮出现的 ⋯ 按钮（absolute right-2，约
              // 28px 宽）留出净空，否则标题的 truncate 省略号会截到按钮的位置，悬浮时两处
              // 的"点点"重叠在一起，视觉上看起来像三个点在随鼠标移动时跳动/漂移。
              className={`block rounded-lg py-2 pl-3 pr-8 hover:bg-surface ${active ? "bg-surface" : ""}`}
            >
              <span className="flex items-center gap-1.5">
                {task.pinned && (
                  <PinIcon width={12} height={12} className="shrink-0 text-text-secondary" />
                )}
                {task.starred && (
                  <StarIcon width={12} height={12} className="shrink-0 text-text-secondary" />
                )}
                <span className="truncate text-[13px] font-normal" data-no-i18n={task.title ? true : undefined}>
                  {task.title || "（未命名任务）"}
                </span>
              </span>
              {task.agent_name && (
                <span className="text-xs text-text-secondary">@{task.agent_name}</span>
              )}
            </Link>
            <button
              type="button"
              aria-label="更多选项"
              aria-haspopup="menu"
              aria-expanded={openMenuId === task.id}
              onClick={() => setOpenMenuId(openMenuId === task.id ? null : task.id)}
              className="absolute right-2 top-2 hidden rounded px-1.5 text-text-secondary hover:bg-sidebar hover:text-text group-hover:block group-focus-within:block focus-visible:block"
            >
              ⋯
            </button>
            {openMenuId === task.id && (
              <TaskListMenu
                task={task}
                projects={projects}
                // 分享只负责复制并返回结果，不关菜单：反馈文案与延时关闭由 TaskListMenu 自管，
                // 延时结束后经 onClose 回传关闭（成功/失败同一路径）。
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
    <section
      aria-label="任务历史"
      className={`flex min-h-0 flex-1 flex-col pt-2 ${simple ? "border-t border-border/60" : "border-t border-border"}`}
    >
      <div className="flex shrink-0 items-center justify-between px-3 py-2">
        <button
          type="button"
          onClick={toggleRecent}
          aria-expanded={showRecent}
          className="flex items-center gap-1.5 text-sm font-normal text-text-secondary hover:text-text"
        >
          {showRecent ? <ChevronDownIcon width={13} height={13} /> : <ChevronRightIcon width={13} height={13} />}
          <ClockIcon width={14} height={14} />
          {simple ? "最近" : "最近对话"}
        </button>
        {!simple && (
          <button
            type="button"
            onClick={requestTaskSearch}
            className="rounded px-2 py-1 text-xs text-text-secondary hover:bg-surface hover:text-text"
          >
            搜索全部
          </button>
        )}
      </div>
      {showRecent && (
        <div className="min-h-0 flex-1 overflow-y-auto">
          {simple ? (
            sortTasks(tasks).length === 0 ? (
              <p className="px-3 py-2 text-xs text-text-secondary">还没有任务。</p>
            ) : (
              <ul>{sortTasks(tasks).map(renderSimpleTaskRow)}</ul>
            )
          ) : (
            <>
              {visible.length === 0 && projects.length === 0 && (
                <p className="px-3 py-2 text-xs text-text-secondary">还没有对话。</p>
              )}
              <ul>{visible.map(renderTaskRow)}</ul>
              {showProjects && projects.map((project) => (
                <ProjectFolder
                  key={project.id}
                  project={project}
                  tasks={byProject.get(project.id) ?? []}
                  renderTask={renderTaskRow}
                />
              ))}
              <ArchivedSection
                expanded={archOpen}
                tasks={archived}
                onToggle={toggleArchivedSection}
                onRestore={(task) => void handleRestore(task)}
                onDelete={(task) => setPendingDelete({ task, archived: true })}
              />
            </>
          )}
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
