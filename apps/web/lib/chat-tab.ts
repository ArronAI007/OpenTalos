export type ChatTab = "chat" | "trace";

// ?tab=runs 是 /runs 的兼容跳转：落到轨迹页的“运行记录”视图。
export function tabFromSearch(search: string): ChatTab {
  const value = new URLSearchParams(search).get("tab");
  return value === "trace" || value === "runs" ? "trace" : "chat";
}

export function hrefForTab(pathname: string, tab: ChatTab): string {
  return tab === "trace" ? `${pathname}?tab=trace` : pathname;
}
