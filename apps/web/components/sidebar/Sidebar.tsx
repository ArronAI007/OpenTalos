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
import { useLocalizedDom } from "@/lib/use-localized-dom";
import {
  ActivityIcon,
  BeakerIcon,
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
  agentrl: BeakerIcon,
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

  // Cmd/Ctrl+K 与首页“全部”按钮都打开同一个任务搜索弹窗。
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
  const renderGroup = (group: (typeof NAVIGATION_GROUPS)[number]) => (
    <div
      key={group.id}
      className={
        group.id === NAVIGATION_GROUPS[0].id
          ? "pb-2"
          : "border-t border-border/70 pb-2 pt-3"
      }
    >
      {group.label && (
        <p className="mb-1 px-2 text-[11px] font-medium text-text-secondary">
          {group.label}
        </p>
      )}
      <div className="space-y-0.5">
        {group.items.map((item) => {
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
        })}
      </div>
    </div>
  );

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

        <div className="shrink-0 overflow-y-auto px-0.5">
          {renderGroup(NAVIGATION_GROUPS[0])}
        </div>
        <TaskList />
        <div className="shrink-0 overflow-y-auto px-0.5 pt-2">
          {NAVIGATION_GROUPS.slice(1).map(renderGroup)}
        </div>

        <button
          type="button"
          onClick={() => {
            onCloseMobile();
            setSettingsOpen(true);
          }}
          className={`${navLinkCls} mb-2 border-t border-border pt-3 ${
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
      </nav>
      <SearchModal open={searchOpen} onClose={closeSearch} />
      <SettingsDialog open={settingsOpen} onClose={() => setSettingsOpen(false)} />
    </>
  );
}
