import type { UiMode } from "./ui-mode";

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
  | "agentrl"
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
    id: "use",
    label: "使用",
    items: [
      { href: "/", label: "新对话", icon: "chat" },
      { href: "/agents", label: "Agent", icon: "agent" },
      { href: "/conversations", label: "本机会话", icon: "conversation" },
      { href: "/knowledge", label: "知识库", icon: "memory" },
      { href: "/resources", label: "资源库", icon: "library" },
    ],
  },
  {
    id: "workbench",
    label: "工作台",
    items: [
      { href: "/deepresearch", label: "DeepResearch", icon: "deepresearch" },
      { href: "/agentrl", label: "AgentRL", icon: "agentrl" },
      { href: "/eval", label: "评估中心", icon: "eval" },
    ],
  },
  {
    id: "observability",
    label: "观测",
    items: [
      { href: "/usage", label: "用量", icon: "usage" },
      { href: "/billing", label: "计费", icon: "usage" },
    ],
  },
];

export const AGENTRL_NAV_ITEMS: NavigationItem[] = [
  { href: "/agentrl", label: "总览", icon: "agentrl" },
  { href: "/agentrl/capture", label: "轨迹接入", icon: "runs" },
  { href: "/agentrl/datasets", label: "数据集与奖励", icon: "library" },
  { href: "/agentrl/runs", label: "训练任务", icon: "usage" },
  { href: "/agentrl/evals", label: "评估与发布", icon: "eval" },
  { href: "/agentrl/backends", label: "运行环境", icon: "security" },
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
  { href: "/skills", label: "技能" },
  { href: "/mcp", label: "MCP" },
  { href: "/memory", label: "记忆" },
  { href: "/plugins", label: "OpenTalos 插件" },
] as const;

const SIMPLE_NAV_ITEMS = [
  { href: "/conversations", label: "历史会话" },
  { href: "/deepresearch", label: "深度研究" },
  { href: "/skills", label: "技能与模板" },
  { href: "/projects", label: "项目与文件" },
  { href: "/knowledge", label: "知识库" },
] as const;

export function navigationItemForPath(
  pathname: string,
  mode: UiMode = "advanced",
): {
  section: string;
  label: string;
} | null {
  if (mode === "simple") {
    if (pathname === "/" || pathname.startsWith("/t/")) {
      return { section: "工作台", label: "新建任务" };
    }
    const simple = SIMPLE_NAV_ITEMS.find(
      (item) => pathname === item.href || pathname.startsWith(`${item.href}/`)
    );
    if (simple) return { section: "工作台", label: simple.label };
  }
  if (pathname === SETTINGS_NAV_ITEM.href) {
    return { section: "设置", label: SETTINGS_NAV_ITEM.label };
  }
  if (pathname === "/" || pathname.startsWith("/t/")) {
    return { section: "使用", label: "新对话" };
  }
  const agentrl = AGENTRL_NAV_ITEMS.find(
    (item) =>
      !item.href.startsWith("/eval") &&
      (
        pathname === item.href ||
        (item.href !== "/agentrl" && pathname.startsWith(`${item.href}/`))
      )
  );
  if (agentrl) {
    return { section: "工作台", label: agentrl.label };
  }
  for (const group of NAVIGATION_GROUPS) {
    const item = group.items.find(
      (candidate) =>
        pathname === candidate.href ||
        pathname.startsWith(`${candidate.href}/`)
    );
    if (item) {
      return {
        section: group.label ?? "使用",
        label: item.label,
      };
    }
  }
  const resource = RESOURCE_DETAIL_ITEMS.find(
    (item) =>
      pathname === item.href || pathname.startsWith(`${item.href}/`)
  );
  if (resource) {
    return { section: "资源库", label: resource.label };
  }
  const setting = [...SETTINGS_NAV_ITEMS]
    .sort((left, right) => right.href.length - left.href.length)
    .find(
      (item) =>
        pathname === item.href || pathname.startsWith(`${item.href}/`)
    );
  if (setting) {
    return { section: "设置", label: setting.label };
  }
  return null;
}
