export type NavigationIcon =
  | "agent"
  | "chat"
  | "conversation"
  | "library"
  | "skills"
  | "mcp"
  | "memory"
  | "runs"
  | "eval"
  | "deepresearch"
  | "security"
  | "provider"
  | "route"
  | "routeGroups"
  | "gateway"
  | "usage"
  | "privacy"
  | "plugins";

export interface NavigationItem {
  href: string;
  label: string;
  icon: NavigationIcon;
}

export interface NavigationGroup {
  id: string;
  label?: string;
  items: NavigationItem[];
}

export const NAVIGATION_GROUPS: NavigationGroup[] = [
  {
    id: "workbench",
    label: "工作台",
    items: [
      { href: "/agents", label: "助理", icon: "agent" },
      { href: "/experts", label: "专家·技能·连接器", icon: "skills" },
      { href: "/knowledge", label: "知识库", icon: "memory" },
      { href: "/projects", label: "项目与文件", icon: "library" },
      { href: "/deepresearch", label: "深度研究", icon: "deepresearch" },
      { href: "/conversations", label: "历史会话", icon: "conversation" },
      { href: "/resources", label: "资源库", icon: "library" },
    ],
  },
  {
    id: "console",
    label: "控制台",
    items: [
      { href: "/providers", label: "模型与供应商", icon: "provider" },
      { href: "/gateway", label: "本地网关", icon: "gateway" },
      { href: "/routing", label: "路由", icon: "route" },
      { href: "/usage", label: "用量与成本", icon: "usage" },
      { href: "/eval", label: "评估中心", icon: "eval" },
    ],
  },
];

export const SETTINGS_NAV_ITEM = {
  href: "/settings",
  label: "设置",
} as const;

export const SETTINGS_MODEL_NAV_ITEMS = [
  { href: "/providers", label: "供应商", icon: "provider" },
  { href: "/providers/import", label: "Provider 导入", icon: "provider" },
  { href: "/routing", label: "路由", icon: "route" },
  { href: "/routing-groups", label: "路由组", icon: "routeGroups" },
  { href: "/gateway", label: "网关", icon: "gateway" },
] as const;

export const SETTINGS_SECURITY_NAV_ITEMS = [
  { href: "/privacy", label: "隐私与脱敏", icon: "privacy" },
  { href: "/security", label: "安全与共享", icon: "security" },
] as const;

export const SETTINGS_NAV_ITEMS = [
  ...SETTINGS_MODEL_NAV_ITEMS,
  ...SETTINGS_SECURITY_NAV_ITEMS,
  { href: "/subscriptions", label: "订阅账号", icon: "provider" },
] as const;

export function isNavigationItemActive(
  pathname: string,
  href: string
): boolean {
  const hrefPath = href.split("?", 1)[0];
  // 任务页是“对话”的延续：从对话页或 Agent 页新建任务后都落在 /t/<id>。
  if (hrefPath === "/") {
    return pathname === "/" || pathname.startsWith("/t/");
  }
  return pathname === hrefPath || pathname.startsWith(`${hrefPath}/`);
}

const RESOURCE_DETAIL_ITEMS = [
  { href: "/mcp", label: "MCP" },
  { href: "/memory", label: "记忆" },
  { href: "/plugins", label: "OpenTalos 插件" },
] as const;

export function navigationItemForPath(
  pathname: string,
): {
  section: string;
  label: string;
} | null {
  if (pathname === SETTINGS_NAV_ITEM.href) {
    return { section: "设置", label: SETTINGS_NAV_ITEM.label };
  }
  if (pathname === "/" || pathname.startsWith("/t/")) {
    return { section: "工作台", label: "新建任务" };
  }
  if (pathname === "/skills" || pathname.startsWith("/skills/")) {
    return { section: "工作台", label: "专家·技能·连接器" };
  }

  // Exact matches win over prefix matches so /providers stays in 控制台 while
  // /providers/import can still resolve to its dedicated 设置 entry.
  for (const group of NAVIGATION_GROUPS) {
    const item = group.items.find((candidate) => pathname === candidate.href);
    if (item) return { section: group.label ?? "工作台", label: item.label };
  }
  for (const setting of SETTINGS_NAV_ITEMS) {
    if (pathname === setting.href) return { section: "设置", label: setting.label };
  }
  for (const resource of RESOURCE_DETAIL_ITEMS) {
    if (pathname === resource.href) return { section: "资源库", label: resource.label };
  }

  type Candidate = { href: string; section: string; label: string; setting: boolean };
  const candidates: Candidate[] = [];
  for (const group of NAVIGATION_GROUPS) {
    for (const item of group.items) {
      if (pathname.startsWith(`${item.href}/`)) {
        candidates.push({
          href: item.href,
          section: group.label ?? "工作台",
          label: item.label,
          setting: false,
        });
      }
    }
  }
  for (const resource of RESOURCE_DETAIL_ITEMS) {
    if (pathname.startsWith(`${resource.href}/`)) {
      candidates.push({
        href: resource.href,
        section: "资源库",
        label: resource.label,
        setting: false,
      });
    }
  }
  for (const setting of SETTINGS_NAV_ITEMS) {
    if (pathname.startsWith(`${setting.href}/`)) {
      candidates.push({
        href: setting.href,
        section: "设置",
        label: setting.label,
        setting: true,
      });
    }
  }
  candidates.sort((a, b) => b.href.length - a.href.length || Number(b.setting) - Number(a.setting));
  const match = candidates[0];
  return match ? { section: match.section, label: match.label } : null;
}
