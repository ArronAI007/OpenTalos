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

  const renderNavItem = (item: (typeof NAVIGATION_GROUPS)[number]["items"][number]) => {
    const Icon = ICONS[item.icon];
    const active = isNavigationItemActive(pathname, item.href);
    return (
      <Link
        key={item.href}
        href={item.href}
        onClick={onCloseMobile}
        aria-current={active ? "page" : undefined}
        className={`group relative flex items-center gap-2.5 rounded-xl px-2.5 py-1.5 text-sm transition-all ${
          active
            ? "bg-surface font-medium text-text shadow-sm ring-1 ring-border"
            : "text-text hover:bg-surface/75"
        }`}
      >
        {active && (
          <span
            aria-hidden="true"
            className="absolute left-0 top-1/2 h-4 w-0.5 -translate-y-1/2 rounded-full bg-accent"
          />
        )}
        <span
          className={`flex h-6 w-6 shrink-0 items-center justify-center rounded-lg transition-colors ${
            active
              ? "bg-accent/10 text-accent"
              : "text-text-secondary group-hover:bg-background group-hover:text-accent"
          }`}
        >
          <Icon width={16} height={16} />
        </span>
        <span className="min-w-0 truncate">{item.label}</span>
      </Link>
    );
  };

  return (
    <>
      {collapsed && (
        <SidebarRail
          className="hidden md:flex"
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
          <Link
            href="/"
            onClick={onCloseMobile}
            className="flex items-center gap-2 rounded-xl border border-border bg-surface px-3 py-2.5 text-sm font-medium text-text transition-colors hover:border-text-secondary"
          >
            <span aria-hidden="true" className="text-base leading-none">＋</span>
            <span>新建任务</span>
          </Link>
        </div>

        <div className="min-h-0 flex-1 overflow-y-auto">
          <div className="space-y-1 px-0.5 pt-2">
            {NAVIGATION_GROUPS.map((group, index) => (
              <div key={group.id}>
                {index > 0 && <div className="mx-2 my-2 border-t border-border/70" />}
                {group.label && (
                  <p className="flex items-center gap-1.5 px-2 pb-1 pt-1 text-[10px] font-semibold tracking-[0.14em] text-text-secondary/80">
                    <span
                      aria-hidden="true"
                      className={`h-1.5 w-1.5 rounded-full ${
                        group.id === "workbench" ? "bg-indigo-400" : "bg-emerald-500"
                      }`}
                    />
                    {group.label}
                  </p>
                )}
                <div className="space-y-1">{group.items.map(renderNavItem)}</div>
              </div>
            ))}
          </div>
          <TaskList />
        </div>

        <div className="mx-0.5 mt-2 shrink-0 rounded-xl border border-border bg-surface p-2.5">
          <div className="flex items-center gap-1.5 text-xs font-medium text-text">
            <span className="h-1.5 w-1.5 rounded-full bg-emerald-500" />
            本地优先
          </div>
          <p className="mt-1 text-[11px] leading-4 text-text-secondary">
            数据、密钥与知识库保存在本机
          </p>
        </div>
        <div className="mt-1 shrink-0 border-t border-border/70 px-0.5 pt-2">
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
