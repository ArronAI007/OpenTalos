"use client";

import { useEffect, useState } from "react";
import { usePathname } from "next/navigation";
import { Sidebar } from "@/components/sidebar/Sidebar";
import { TopBar } from "@/components/TopBar";
import { MenuIcon } from "@/components/ui/icons";
import { RouteBreadcrumb } from "./RouteBreadcrumb";
import { useLocalizedDom } from "@/lib/use-localized-dom";
import { useUiMode } from "@/lib/ui-mode";
import { hydrateAppearance } from "@/lib/appearance";
import { getAppSettings } from "@/lib/settings-api";
import { ensureUsageOverview } from "@/lib/usage-cache";

const SIDEBAR_COLLAPSED_KEY = "opentalos.sidebarCollapsed";

export function AppShell({ children }: { children: React.ReactNode }) {
  const [collapsed, setCollapsed] = useState(false);
  // 移动端（<md）抽屉开关；桌面端始终可见，靠 collapsed 控制宽/窄。
  const [mobileOpen, setMobileOpen] = useState(false);
  const [language, setLanguage] = useState<"zh" | "en">("zh");
  useLocalizedDom(null, language);
  const pathname = usePathname();
  const uiMode = useUiMode();
  const simpleHome = uiMode === "simple" && pathname === "/";
  // TopBar 是"下一次新建任务用什么 agent 类型"的全局偏好选择器（HomeComposer 和侧栏
  // "新建任务"都读它），只在会用到它的页面显示：首页（创建新任务）和任务页（查看当前任务）；
  // /agents /skills /eval 等管理页与"新建任务"无关，不显示。
  const showTopBar = pathname === "/" || pathname.startsWith("/t/");

  // Apply the saved look before the settings API answers, then reconcile.
  useEffect(() => {
    hydrateAppearance(() => getAppSettings());
    // Warm the usage cache before the user opens 总览.
    void ensureUsageOverview();
  }, []);

  useEffect(() => {
    const readLanguage = () => {
      setLanguage(localStorage.getItem("opentalos.language") === "en" ? "en" : "zh");
    };
    readLanguage();
    window.addEventListener("opentalos-settings-changed", readLanguage);
    return () => window.removeEventListener("opentalos-settings-changed", readLanguage);
  }, []);

  useEffect(() => {
    const saved = localStorage.getItem(SIDEBAR_COLLAPSED_KEY);
    // 挂载后再读取 localStorage（SSR 阶段不可用），避免与首屏渲染水合不一致。
    // eslint-disable-next-line react-hooks/set-state-in-effect
    if (saved === "1") setCollapsed(true);
  }, []);

  // 路由变化时收起移动端抽屉（点导航项后自动关闭）。
  useEffect(() => {
    // eslint-disable-next-line react-hooks/set-state-in-effect
    setMobileOpen(false);
  }, [pathname]);

  // 抽屉打开时按 Esc 关闭。
  useEffect(() => {
    if (!mobileOpen) return;
    const onKey = (event: KeyboardEvent) => {
      if (event.key === "Escape") setMobileOpen(false);
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [mobileOpen]);

  const toggleCollapse = () => {
    const next = !collapsed;
    setCollapsed(next);
    // 折叠时写 "1"、展开时删除，刷新后按上次偏好恢复。
    if (next) localStorage.setItem(SIDEBAR_COLLAPSED_KEY, "1");
    else localStorage.removeItem(SIDEBAR_COLLAPSED_KEY);
  };

  return (
    <div className="contents">
      <Sidebar
        collapsed={collapsed}
        mobileOpen={mobileOpen}
        onToggleCollapse={toggleCollapse}
        onCloseMobile={() => setMobileOpen(false)}
      />
      <div className="flex min-w-0 flex-1 flex-col">
        {/* 移动端顶部条：md 以下显示汉堡；桌面沿用 TopBar（仅首页/任务页）。 */}
        <header className="flex items-center gap-2 border-b border-border px-3 py-2 md:hidden">
          <button
            type="button"
            aria-label="打开导航"
            onClick={() => setMobileOpen(true)}
            className="rounded-lg p-1.5 text-text-secondary hover:bg-sidebar"
          >
            <MenuIcon />
          </button>
          <span className="text-sm font-semibold tracking-tight">OpenTalos</span>
        </header>
        {!simpleHome && <RouteBreadcrumb />}
        {showTopBar && !simpleHome && <TopBar />}
        <main className="flex-1 overflow-y-auto">{children}</main>
      </div>
    </div>
  );
}
