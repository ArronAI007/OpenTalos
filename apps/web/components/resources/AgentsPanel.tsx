"use client";

import Link from "next/link";
import { useState } from "react";

import {
  type AgentLocalResource,
  type AgentPlatformAgent,
} from "@/lib/agent-platform-api";
import type { CustomAgent } from "@/lib/api";
import { TerminalIcon } from "@/components/ui/icons";
import { EmptyState } from "@/components/ui/ManagementPage";
import { compareVersionsDescending } from "@/lib/resource-sections";

export function AgentsPanel({
  agents,
  customAgents,
  localResources,
  query,
}: {
  agents: AgentPlatformAgent[];
  customAgents: CustomAgent[];
  localResources: AgentLocalResource[];
  query: string;
}) {
  const [typeFilter, setTypeFilter] = useState<"all" | "external" | "custom">(
    "all"
  );
  const [configFilter, setConfigFilter] = useState<
    "all" | "configured" | "unconfigured"
  >("all");
  const [sortBy, setSortBy] = useState<"name" | "version" | "resources">(
    "name"
  );
  const [view, setView] = useState<"cards" | "list">("cards");

  const items = [
    ...agents.map((agent) => ({
      id: agent.id,
      name: agent.name,
      version: agent.version,
      description: agent.compatibility_path,
      capabilities: agent.capabilities,
      resourceCount: localResources.filter(
        (item) => item.agent_id === agent.id
      ).length,
      external: true,
      configured: agent.configuration_ready && Boolean(agent.binding),
      canConfigure: agent.supports_configuration,
      path: agent.config_path ?? agent.install_path ?? "",
    })),
    ...customAgents.map((agent) => ({
      id: agent.id,
      name: agent.name,
      version: null,
      description: agent.description,
      capabilities: agent.skills,
      resourceCount: 0,
      external: false,
      configured: false,
      canConfigure: false,
      path: "",
    })),
  ]
    .filter((agent) => {
      if (!query) return true;
      return `${agent.name} ${agent.description} ${agent.capabilities.join(" ")} ${agent.path}`
        .toLowerCase()
        .includes(query);
    })
    .filter(
      (agent) =>
        typeFilter === "all" ||
        (typeFilter === "external" ? agent.external : !agent.external)
    )
    .filter((agent) => {
      if (configFilter === "all") return true;
      return configFilter === "configured" ? agent.configured : !agent.configured;
    })
    .sort((left, right) => {
      if (sortBy === "resources") return right.resourceCount - left.resourceCount;
      if (sortBy === "version") {
        return compareVersionsDescending(left.version, right.version);
      }
      return left.name.localeCompare(right.name);
    });

  if (items.length === 0) {
    return (
      <EmptyState
        title={query ? "没有匹配的 Agent" : "还没有可管理的 Agent"}
        description={
          query
            ? "试试清除搜索或放宽筛选条件。"
            : "先到 Agent 页面发现本机安装的 Agent。"
        }
        action={
          query ? undefined : (
            <Link
              href="/agents"
              className="rounded-lg border border-border px-3 py-1.5 text-sm hover:bg-sidebar"
            >
              去发现 Agent
            </Link>
          )
        }
      />
    );
  }

  const toolbar = (
    <div className="mb-3 flex flex-wrap items-center gap-2 text-xs text-text-secondary">
      <select
        value={typeFilter}
        onChange={(event) =>
          setTypeFilter(event.target.value as typeof typeFilter)
        }
        className="rounded-lg border border-border bg-surface px-2 py-1 text-xs"
        aria-label="Agent 类型"
      >
        <option value="all">全部类型</option>
        <option value="external">本机 Agent</option>
        <option value="custom">OpenTalos 自建</option>
      </select>
      <select
        value={configFilter}
        onChange={(event) =>
          setConfigFilter(event.target.value as typeof configFilter)
        }
        className="rounded-lg border border-border bg-surface px-2 py-1 text-xs"
        aria-label="配置状态"
      >
        <option value="all">全部状态</option>
        <option value="configured">已配置</option>
        <option value="unconfigured">未配置</option>
      </select>
      <select
        value={sortBy}
        onChange={(event) => setSortBy(event.target.value as typeof sortBy)}
        className="rounded-lg border border-border bg-surface px-2 py-1 text-xs"
        aria-label="排序"
      >
        <option value="name">按名称</option>
        <option value="version">按版本</option>
        <option value="resources">按资源数</option>
      </select>
      <span className="flex-1" />
      <div className="flex rounded-lg border border-border p-0.5">
        {(["cards", "list"] as const).map((mode) => (
          <button
            key={mode}
            type="button"
            onClick={() => setView(mode)}
            aria-pressed={view === mode}
            className={`rounded px-2 py-0.5 text-xs ${
              view === mode
                ? "bg-sidebar text-text"
                : "text-text-secondary hover:text-text"
            }`}
          >
            {mode === "cards" ? "卡片" : "列表"}
          </button>
        ))}
      </div>
    </div>
  );

  const actions = (agent: (typeof items)[number]) => (
    <div className="flex shrink-0 gap-1">
      {agent.external ? (
        <Link
          href={`/agents?focus=${encodeURIComponent(agent.id)}`}
          className="rounded border border-border px-2 py-0.5 text-[11px] hover:bg-sidebar"
        >
          {agent.canConfigure ? "配置" : "详情"}
        </Link>
      ) : (
        <Link
          href="/agents"
          className="rounded border border-border px-2 py-0.5 text-[11px] hover:bg-sidebar"
        >
          详情
        </Link>
      )}
    </div>
  );

  if (view === "list") {
    return (
      <div>
        {toolbar}
        <div className="divide-y divide-border overflow-hidden rounded-lg border border-border bg-surface">
          {items.map((agent) => (
            <div
              key={`${agent.external ? "external" : "custom"}:${agent.id}`}
              className="flex items-center gap-3 px-4 py-2 text-sm"
            >
              <TerminalIcon
                width={15}
                height={15}
                className="shrink-0 text-text-secondary"
              />
              <span
                data-no-i18n
                className="min-w-0 flex-1 truncate font-medium"
              >
                {agent.name}
              </span>
              <span className="shrink-0 text-[11px] text-text-secondary">
                {agent.version ? `v${agent.version}` : agent.external ? "本机" : "自建"}
              </span>
              <span
                className={`shrink-0 text-[11px] ${
                  !agent.external
                    ? "text-text-secondary"
                    : agent.configured
                      ? "text-emerald-600"
                      : "text-amber-600"
                }`}
              >
                {agent.external
                  ? agent.configured
                    ? "已配置"
                    : "未配置"
                  : "自建"}
              </span>
              <span className="hidden w-24 shrink-0 text-right text-[11px] text-text-secondary md:inline">
                {agent.resourceCount > 0 ? `${agent.resourceCount} 资源` : ""}
              </span>
              {actions(agent)}
            </div>
          ))}
        </div>
      </div>
    );
  }

  return (
    <div>
      {toolbar}
      <div className="grid gap-2 md:grid-cols-2 xl:grid-cols-3">
        {items.map((agent) => (
          <div
            key={`${agent.external ? "external" : "custom"}:${agent.id}`}
            className="flex h-full flex-col rounded-lg border border-border bg-surface p-4 hover:border-text-secondary"
          >
            <div className="flex items-start gap-2">
              <TerminalIcon
                width={16}
                height={16}
                className="mt-0.5 shrink-0 text-text-secondary"
              />
              <div className="min-w-0 flex-1">
                <div className="flex items-center justify-between gap-2">
                  <Link
                    href={
                      agent.external
                        ? `/agents?focus=${encodeURIComponent(agent.id)}`
                        : "/agents"
                    }
                    data-no-i18n
                    className="min-w-0 truncate text-sm font-medium hover:underline"
                  >
                    {agent.name}
                  </Link>
                  {agent.version ? (
                    <span className="shrink-0 text-[11px] text-text-secondary">
                      v{agent.version}
                    </span>
                  ) : (
                    <span className="shrink-0 rounded-full bg-sidebar px-1.5 py-0.5 text-[10px] text-text-secondary">
                      {agent.external ? "本机" : "自建"}
                    </span>
                  )}
                </div>
                <div className="mt-1 flex items-center gap-2 text-[10px] text-text-secondary">
                  {agent.external ? (
                    <span
                      className={
                        agent.configured
                          ? "text-emerald-600"
                          : "text-amber-600"
                      }
                    >
                      {agent.configured ? "已配置" : "未配置"}
                    </span>
                  ) : (
                    <span>OpenTalos 自建</span>
                  )}
                  {agent.resourceCount > 0 && (
                    <span>{agent.resourceCount} 个本地资源</span>
                  )}
                </div>
              </div>
            </div>
            <p
              data-no-i18n
              title={agent.description}
              className="mt-2 line-clamp-2 min-h-8 text-xs text-text-secondary"
            >
              {agent.description}
            </p>
            <div className="mt-auto flex items-end justify-between gap-2 pt-2">
              <p className="min-w-0 truncate text-[11px] text-text-secondary">
                {agent.capabilities.slice(0, 3).join(" · ")}
                {agent.capabilities.length > 3
                  ? ` +${agent.capabilities.length - 3}`
                  : ""}
              </p>
              {actions(agent)}
            </div>
          </div>
        ))}
      </div>
    </div>
  );
}
