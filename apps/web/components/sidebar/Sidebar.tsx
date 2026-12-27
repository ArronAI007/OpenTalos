"use client";

import { useEffect, useRef, useState } from "react";
import type { ComponentType, SVGProps } from "react";
import Link from "next/link";
import { usePathname } from "next/navigation";

import { SearchModal } from "@/components/search/SearchModal";
import { fetchReleaseInfo } from "@/lib/release-api";
import { isTaskSearchShortcut } from "@/lib/keyboard";
import { OPEN_TASK_SEARCH_EVENT } from "@/lib/task-search-events";
import { SettingsDialog } from "@/components/settings/SettingsDialog";
import { ThemeToggle } from "@/components/ThemeToggle";
import { useLocalizedDom } from "@/lib/use-localized-dom";
import {
  ActivityIcon,
  BrainIcon,
  ChartBarIcon,
  ChevronDownIcon,
  ChevronRightIcon,
  KeyIcon,
  LayoutGridIcon,
  LibraryIcon,
  MessageCircleIcon,
  MessageSquareIcon,
  PuzzleIcon,
  RouteIcon,
  ServerIcon,
  SettingsIcon,
  ShieldIcon,
  SparklesIcon,
  TelescopeIcon,
  TerminalIcon,
  UsersIcon,
  XIcon,
} from "@/components/ui/icons";
import {
  NAVIGATION_GROUPS,
  isNavigationItemActive,
  SETTINGS_NAV_ITEMS,
  SETTINGS_NAV_ITEM,
  type NavigationIcon,
} from "@/lib/navigation";

import { SidebarRail, TaskList } from "./SidebarClient";
import { SidebarHeader } from "./SidebarHeader";
import {
  readUiMode,
  UI_MODE_CHANGED_EVENT,
  writeUiMode,
  type UiMode,
} from "@/lib/ui-mode";

interface SidebarProps {
  collapsed: boolean;
  mobileOpen: boolean;
  onToggleCollapse: () => void;
  onCloseMobile: () => void;
}

const navLinkCls =
  "flex items-center gap-2 rounded-lg px-3 py-2 text-sm transition-colors";

const ICONS: Record<NavigationIcon, ComponentType<SVGProps<SVGSVGElement>>> = {
  agent: TerminalIcon,
  chat: MessageCircleIcon,
  conversation: MessageSquareIcon,
  library: LibraryIcon,
  skills: SparklesIcon,
  mcp: ServerIcon,
  memory: BrainIcon,
  runs: ActivityIcon,
  eval: ChartBarIcon,
  deepresearch: TelescopeIcon,
  security: ShieldIcon,
  provider: KeyIcon,
  route: RouteIcon,
  routeGroups: LayoutGridIcon,
  gateway: ServerIcon,
  usage: ChartBarIcon,
  privacy: ShieldIcon,
  plugins: PuzzleIcon,
};

export function Sidebar({
  collapsed,
  mobileOpen,
  onToggleCollapse,
  onCloseMobile,
}: SidebarProps) {
  const pathname = usePathname();
  const [searchOpen, setSearchOpen] = useState(false);
  const [settingsOpen, setSettingsOpen] = useState(false);
  const [language, setLanguage] = useState<"zh" | "en">("zh");
  const [version, setVersion] = useState<string | null>(null);
  const [workbenchOpen, setWorkbenchOpen] = useState(false);
  const [agentsOpen, setAgentsOpen] = useState(true);
  const [uiMode, setUiMode] = useState<UiMode>("simple");
  const navRef = useRef<HTMLElement | null>(null);
  useLocalizedDom(navRef, language);
  useEffect(() => {
    let cancelled = false;
    fetchReleaseInfo()
      .then((info) => {
        if (!cancelled) setVersion(info.version);
      })
      .catch(() => undefined);
    return () => {
      cancelled = true;
    };
  }, []);

  useEffect(() => {
    // eslint-disable-next-line react-hooks/set-state-in-effect
    setWorkbenchOpen(localStorage.getItem("opentalos.sidebarWorkbench") === "1");
    setAgentsOpen(localStorage.getItem("opentalos.sidebarAgents") !== "0");
    setUiMode(readUiMode());
  }, []);

  useEffect(() => {
    const onChange = (event: Event) => {
      const detail = (event as CustomEvent<UiMode>).detail;
      setUiMode(detail === "advanced" ? "advanced" : readUiMode());
    };
    window.addEventListener(UI_MODE_CHANGED_EVENT, onChange);
    return () => window.removeEventListener(UI_MODE_CHANGED_EVENT, onChange);
  }, []);

  useEffect(() => {
    const read = () => {
      setLanguage(localStorage.getItem("opentalos.language") === "en" ? "en" : "zh");
    };
    read();
    window.addEventListener("opentalos-settings-changed", read);
    return () => window.removeEventListener("opentalos-settings-changed", read);
  }, []);

  // Cmd/Ctrl+K 与“搜索全部”按钮都打开同一个任务搜索弹窗。
  useEffect(() => {
    const onKeyDown = (event: KeyboardEvent) => {
      if (!isTaskSearchShortcut(event)) return;
      event.preventDefault();
      setSearchOpen(true);
    };
    const onOpenSearch = () => setSearchOpen(true);
    window.addEventListener("keydown", onKeyDown);
    window.addEventListener(OPEN_TASK_SEARCH_EVENT, onOpenSearch);
    return () => {
      window.removeEventListener("keydown", onKeyDown);
      window.removeEventListener(OPEN_TASK_SEARCH_EVENT, onOpenSearch);
    };
  }, []);

  const settingsActive = SETTINGS_NAV_ITEMS.some(
    (item) =>
      pathname === item.href || pathname.startsWith(`${item.href}/`)
  );

  const openSearch = () => setSearchOpen(true);
  const closeSearch = () => setSearchOpen(false);

  const useGroup = NAVIGATION_GROUPS.find((group) => group.id === "use");
  const workbench = NAVIGATION_GROUPS.find((group) => group.id === "workbench");
  const observability = NAVIGATION_GROUPS.find((group) => group.id === "observability");
  const newChat = useGroup?.items.find((item) => item.href === "/");
  const useRest = useGroup?.items.filter((item) => item.href !== "/") ?? [];
  const usageItems = observability?.items ?? [];
  const workbenchItems = [...(workbench?.items ?? []), ...usageItems];
  const workbenchActive =
    workbenchItems.some((item) => isNavigationItemActive(pathname, item.href));
  const showWorkbench = workbenchOpen;
  const agentsActive = useRest.some((item) => isNavigationItemActive(pathname, item.href));
  const showAgents = agentsOpen;
  const simple = uiMode === "simple";
  const simpleItems: Array<{ href: string; label: string; icon: NavigationIcon }> = [
    { href: "/agents", label: "助理", icon: "agent" },
    { href: "/skills", label: "专家·技能·连接器", icon: "skills" },
    { href: "/deepresearch", label: "深度研究", icon: "deepresearch" },
    { href: "/knowledge", label: "知识库", icon: "memory" },
    { href: "/projects", label: "项目与文件", icon: "library" },
    { href: "/conversations", label: "历史会话", icon: "conversation" },
  ];

  const setMode = (next: UiMode) => {
    writeUiMode(next);
    setUiMode(next);
  };

  const renderSimpleNavItem = (item: { href: string; label: string; icon: NavigationIcon }) => {
    const Icon = ICONS[item.icon];
    const active = isNavigationItemActive(pathname, item.href);
    return (
      <Link
        key={item.href}
        href={item.href}
        onClick={onCloseMobile}
        aria-current={active ? "page" : undefined}
        className={`${navLinkCls} ${
          active
            ? "bg-surface font-medium text-text shadow-sm"
            : "text-text-secondary hover:bg-surface hover:text-text"
        }`}
      >
        <Icon width={16} height={16} />
        {item.label}
      </Link>
    );
  };

  const toggleWorkbench = () => {
    const next = !workbenchOpen;
    setWorkbenchOpen(next);
    localStorage.setItem("opentalos.sidebarWorkbench", next ? "1" : "0");
  };

  const toggleAgents = () => {
    const next = !agentsOpen;
    setAgentsOpen(next);
    localStorage.setItem("opentalos.sidebarAgents", next ? "1" : "0");
  };

  const renderNavItem = (item: NonNullable<typeof newChat>) => {
    const Icon = ICONS[item.icon];
    const active = isNavigationItemActive(pathname, item.href);
    return (
      <Link
        key={item.href}
        href={item.href}
        onClick={onCloseMobile}
        aria-current={active ? "page" : undefined}
        className={`${navLinkCls} ${
          active
            ? "bg-surface font-medium text-text shadow-sm"
            : item.href === "/"
              ? "font-medium text-text hover:bg-surface"
              : "text-text-secondary hover:bg-surface hover:text-text"
        }`}
      >
        <Icon width={16} height={16} />
        {item.href === "/" ? (
          <span className="flex items-center gap-1">
            <span aria-hidden="true">＋</span>
            <span>{item.label}</span>
          </span>
        ) : (
          item.label
        )}
      </Link>
    );
  };

  return (
    <>
      {collapsed && (
        <SidebarRail
          className="hidden md:flex"
          uiMode={uiMode}
          onExpand={onToggleCollapse}
          onOpenSearch={openSearch}
        />
      )}
      {mobileOpen && (
        <div
          className="fixed inset-0 z-30 bg-black/40 md:hidden"
          onClick={onCloseMobile}
          aria-hidden="true"
        />
      )}
      <nav
        ref={navRef}
        aria-label="主导航"
        className={`fixed inset-y-0 left-0 z-40 flex w-60 shrink-0 flex-col border-r border-border bg-sidebar p-3 transition-transform duration-200 md:static md:z-auto md:translate-x-0 ${
          collapsed ? "md:hidden" : ""
        } ${mobileOpen ? "translate-x-0" : "-translate-x-full"}`}
      >
        <div className="mb-2 flex justify-end md:hidden">
          <button
            type="button"
            aria-label="关闭导航"
            onClick={onCloseMobile}
            className="rounded-lg p-1.5 text-text-secondary hover:bg-surface"
          >
            <XIcon />
          </button>
        </div>
        <SidebarHeader onOpenSearch={openSearch} onToggleCollapse={onToggleCollapse} />

        <div className="shrink-0 px-0.5">
          {simple ? (
            <Link
              href="/"
              onClick={onCloseMobile}
              className="flex items-center gap-2 rounded-xl border border-border bg-surface px-3 py-2.5 text-sm font-medium text-text transition-colors hover:border-text-secondary"
            >
              <span aria-hidden="true" className="text-base leading-none">＋</span>
              <span>新建任务</span>
            </Link>
          ) : (
            <div className="space-y-0.5">{newChat && renderNavItem(newChat)}</div>
          )}
        </div>
        {simple ? (
          <>
            <div className="shrink-0 space-y-0.5 px-0.5 pt-2">
              {simpleItems.map(renderSimpleNavItem)}
            </div>
            <TaskList simple />
          </>
        ) : (
          <>
            <TaskList />
            <div className="max-h-[45vh] shrink-0 overflow-y-auto border-t border-border/70 px-0.5 pt-2">
          <button
            type="button"
            onClick={toggleAgents}
            aria-expanded={showAgents}
            aria-controls="sidebar-agents"
            className={`flex w-full items-center gap-1.5 rounded-lg px-2 py-1.5 text-left text-xs font-medium ${
              agentsActive ? "text-text" : "text-text-secondary"
            } hover:bg-surface`}
          >
            {showAgents ? (
              <ChevronDownIcon width={13} height={13} />
            ) : (
              <ChevronRightIcon width={13} height={13} />
            )}
            <UsersIcon width={14} height={14} />
            Agent 与资源
          </button>
          {showAgents && (
            <div
              id="sidebar-agents"
              className="ml-3 space-y-0.5 border-l border-border/70 pb-1 pl-1"
            >
              {useRest.map(renderNavItem)}
            </div>
          )}
          {workbenchItems.length > 0 && (
            <div className="mt-1">
              <button
                type="button"
                onClick={toggleWorkbench}
                aria-expanded={showWorkbench}
                aria-controls="sidebar-workbench"
                className={`flex w-full items-center gap-1.5 rounded-lg px-2 py-1.5 text-left text-xs font-medium ${
                  workbenchActive ? "text-text" : "text-text-secondary"
                } hover:bg-surface`}
              >
                {showWorkbench ? (
                  <ChevronDownIcon width={13} height={13} />
                ) : (
                  <ChevronRightIcon width={13} height={13} />
                )}
                <SparklesIcon width={14} height={14} />
                工作台与观测
              </button>
              {showWorkbench && (
                <div
                  id="sidebar-workbench"
                  className="ml-3 space-y-0.5 border-l border-border/70 pb-1 pl-1"
                >
                  {workbenchItems.map(renderNavItem)}
                </div>
              )}
            </div>
          )}
            </div>
          </>
        )}

        {simple && (
          <div className="mx-0.5 mt-2 shrink-0 rounded-xl border border-border bg-surface p-2.5">
            <div className="flex items-center gap-1.5 text-xs font-medium text-text">
              <span className="h-1.5 w-1.5 rounded-full bg-emerald-500" />
              本地优先
            </div>
            <p className="mt-1 text-[11px] leading-4 text-text-secondary">
              数据、密钥与知识库保存在本机
            </p>
          </div>
        )}
        <div className="mt-1 shrink-0 border-t border-border/70 px-0.5 pt-2">
          <div className="mb-2 grid grid-cols-2 gap-1 rounded-lg border border-border bg-surface p-0.5 text-xs">
            <button
              type="button"
              onClick={() => setMode("simple")}
              aria-pressed={simple}
              title="精简工作台"
              className={`rounded-md px-2 py-1 transition-colors ${
                simple ? "bg-sidebar font-medium text-text shadow-sm" : "text-text-secondary hover:text-text"
              }`}
            >
              简单模式
            </button>
            <button
              type="button"
              onClick={() => setMode("advanced")}
              aria-pressed={!simple}
              title="显示完整开发/管理功能"
              className={`rounded-md px-2 py-1 transition-colors ${
                !simple ? "bg-sidebar font-medium text-text shadow-sm" : "text-text-secondary hover:text-text"
              }`}
            >
              高级模式
            </button>
          </div>
          <div className="flex items-center gap-1">
            <button
              type="button"
              onClick={() => {
                onCloseMobile();
                setSettingsOpen(true);
              }}
              className={`${navLinkCls} flex-1 ${
                settingsActive
                  ? "bg-surface font-medium text-text"
                  : "text-text-secondary hover:bg-surface hover:text-text"
              }`}
            >
              <SettingsIcon width={16} height={16} />
              <span className="flex min-w-0 flex-col items-start leading-tight">
                <span>{SETTINGS_NAV_ITEM.label}</span>
                {version && (
                  <span className="text-[10px] font-normal text-text-secondary">v{version}</span>
                )}
              </span>
            </button>
            <ThemeToggle />
          </div>
        </div>
      </nav>
      <SearchModal open={searchOpen} onClose={closeSearch} />
      <SettingsDialog open={settingsOpen} onClose={() => setSettingsOpen(false)} />
    </>
  );
}
