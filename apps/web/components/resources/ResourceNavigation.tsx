"use client";

import type { ComponentType } from "react";

import {
  BrainIcon,
  FileTextIcon,
  KeyIcon,
  PlugIcon,
  ServerIcon,
  SparklesIcon,
  TerminalIcon,
  UsersIcon,
  type IconProps,
} from "@/components/ui/icons";
import type { ResourceSectionId } from "@/lib/resource-sections";

export interface ResourceNavItem {
  id: ResourceSectionId;
  label: string;
  icon: ComponentType<IconProps>;
}

export const RESOURCE_NAV_GROUPS: Array<{
  title: string;
  items: ResourceNavItem[];
}> = [
  {
    title: "Agent",
    items: [{ id: "agents", label: "所有 Agent", icon: UsersIcon }],
  },
  {
    title: "上下文与记忆",
    items: [
      { id: "instructions", label: "指令", icon: FileTextIcon },
      { id: "memory", label: "记忆", icon: BrainIcon },
      { id: "subagents", label: "子代理", icon: UsersIcon },
    ],
  },
  {
    title: "工具与扩展",
    items: [
      { id: "mcp", label: "MCP 服务器", icon: ServerIcon },
      { id: "skills", label: "技能", icon: SparklesIcon },
      { id: "plugins", label: "OpenTalos 插件", icon: PlugIcon },
    ],
  },
  {
    title: "运行时与自动化",
    items: [
      { id: "hooks", label: "Hooks", icon: PlugIcon },
      { id: "environment", label: "环境变量", icon: KeyIcon },
      { id: "commands", label: "斜杠命令", icon: TerminalIcon },
    ],
  },
];

export const RESOURCE_NAV_ITEMS = RESOURCE_NAV_GROUPS.flatMap(
  (group) => group.items
);

export const SECTION_SCOPES: Record<ResourceSectionId, string> = {
  agents: "已安装 Agent 与 OpenTalos 自建 Agent",
  instructions: "本机 Agent 指令与跨 Agent 托管指令",
  memory: "所有 Agent 共享的长期记忆",
  mcp: "OpenTalos 全局 MCP 与跨 Agent 托管配置",
  skills: "OpenTalos 全局技能与跨 Agent 托管技能",
  hooks: "跨 Agent 托管 Hook，应用前请确认目标 Agent",
  environment: "跨 Agent 托管环境变量，值默认隐藏",
  subagents: "本机子代理定义与跨 Agent 托管子代理",
  commands: "本机斜杠命令与跨 Agent 托管命令",
  plugins: "OpenTalos 全局插件与跨 Agent 托管插件",
};

export function ResourceNavigation({
  groups,
  emptyItems,
  active,
  counts,
  showEmpty,
  onToggleEmpty,
  onSelect,
}: {
  groups: Array<{ title: string; items: ResourceNavItem[] }>;
  emptyItems: ResourceNavItem[];
  active: ResourceSectionId;
  counts: Record<ResourceSectionId, number | null>;
  showEmpty: boolean;
  onToggleEmpty: () => void;
  onSelect: (id: ResourceSectionId) => void;
}) {
  return (
    <nav className="border-b border-border pb-4 lg:border-b-0 lg:border-r lg:pb-0 lg:pr-4">
      <div className="space-y-4">
        {groups.map((group) => (
          <NavGroup
            key={group.title}
            title={group.title}
            items={group.items}
            active={active}
            counts={counts}
            onSelect={onSelect}
          />
        ))}
      </div>
      {emptyItems.length > 0 && (
        <div className="mt-3 border-t border-border pt-2">
          <button
            type="button"
            onClick={onToggleEmpty}
            aria-expanded={showEmpty}
            className="flex w-full items-center justify-between rounded-lg px-2.5 py-1.5 text-left text-[11px] text-text-secondary hover:bg-surface"
          >
            <span>未发现资源</span>
            <span>{emptyItems.length}</span>
          </button>
          {showEmpty && (
            <div className="mt-1 space-y-0.5">
              {emptyItems.map((item) => (
                <button
                  key={item.id}
                  type="button"
                  onClick={() => onSelect(item.id)}
                  className="flex w-full items-center gap-2 rounded-lg px-2.5 py-2 text-left text-sm text-text-secondary/60 hover:bg-surface hover:text-text"
                >
                  <item.icon width={15} height={15} className="shrink-0" />
                  <span className="min-w-0 flex-1 truncate">{item.label}</span>
                  <span className="text-[11px]">0</span>
                </button>
              ))}
            </div>
          )}
        </div>
      )}
    </nav>
  );
}

function NavGroup({
  title,
  items,
  active,
  counts,
  onSelect,
}: {
  title: string;
  items: ResourceNavItem[];
  active: ResourceSectionId;
  counts: Record<ResourceSectionId, number | null>;
  onSelect: (id: ResourceSectionId) => void;
}) {
  return (
    <div>
      <p className="mb-1 px-2 text-[11px] font-medium text-text-secondary">
        {title}
      </p>
      <div className="space-y-0.5">
        {items.map((item) => (
          <button
            key={item.id}
            type="button"
            onClick={() => onSelect(item.id)}
            aria-current={active === item.id ? "page" : undefined}
            className={`flex w-full items-center gap-2 rounded-lg px-2.5 py-2 text-left text-sm focus-visible:outline focus-visible:outline-2 focus-visible:outline-accent/50 ${
              active === item.id
                ? "bg-surface font-medium text-text shadow-sm"
                : "text-text-secondary hover:bg-surface hover:text-text"
            }`}
          >
            <item.icon width={15} height={15} className="shrink-0" />
            <span className="min-w-0 flex-1 truncate">{item.label}</span>
            <span className="text-[11px] text-text-secondary">
              {counts[item.id] ?? "…"}
            </span>
          </button>
        ))}
      </div>
    </div>
  );
}
