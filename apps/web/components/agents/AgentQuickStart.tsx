"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import type { ReactNode } from "react";

import {
  listAgentCatalog,
  type AgentPlatformAgent,
} from "@/lib/agent-platform-api";
import {
  listProviderAccounts,
  listRoutingGroups,
} from "@/lib/model-control-api";

export function AgentQuickStart({
  onSelectAgent,
}: {
  onSelectAgent?: (agentId: string) => void;
}) {
  const [providerCount, setProviderCount] = useState(0);
  const [groups, setGroups] = useState(0);
  const [agents, setAgents] = useState<AgentPlatformAgent[]>([]);
  const [collapsed, setCollapsed] = useState(false);
  const [skippedOptional, setSkippedOptional] = useState(false);

  useEffect(() => {
    const saved = localStorage.getItem("opentalos.quickstart.skipOptional") === "1";
    // eslint-disable-next-line react-hooks/set-state-in-effect
    if (saved) setSkippedOptional(true);
  }, []);

  useEffect(() => {
    Promise.allSettled([
      listProviderAccounts(),
      listAgentCatalog(),
      listRoutingGroups(),
    ]).then(([providers, catalog, routingGroups]) => {
      if (providers.status === "fulfilled") {
        setProviderCount(providers.value.filter((account) => account.enabled).length);
      }
      if (catalog.status === "fulfilled") {
        setAgents(catalog.value.filter((agent) => agent.installed));
      }
      if (routingGroups.status === "fulfilled") {
        setGroups(routingGroups.value.length);
      }
    });
  }, []);

  const completed =
    Number(providerCount > 0) +
    Number(agents.length > 0) +
    Number(groups > 0 || skippedOptional);
  const visibleAgents = agents.slice(0, 6);
  const done = completed >= 2;

  useEffect(() => {
    if (done && !localStorage.getItem("opentalos.quickstart.touched")) {
      // eslint-disable-next-line react-hooks/set-state-in-effect
      setCollapsed(true);
    }
  }, [done]);

  const toggleCollapsed = () => {
    localStorage.setItem("opentalos.quickstart.touched", "1");
    setCollapsed((value) => !value);
  };

  const skipOptional = () => {
    localStorage.setItem("opentalos.quickstart.skipOptional", "1");
    setSkippedOptional(true);
  };

  return (
    <div className="mb-6 rounded-lg border border-border bg-surface px-5 py-4">
      <div className="flex items-center gap-2">
        <h2 className="text-sm font-medium">快速上手</h2>
        <span className="text-xs text-text-secondary">已完成 {completed}/3</span>
        <button
          type="button"
          onClick={toggleCollapsed}
          aria-expanded={!collapsed}
          className="ml-auto rounded border border-border px-2 py-0.5 text-[11px] text-text-secondary hover:bg-sidebar"
        >
          {collapsed ? "展开" : "收起"}
        </button>
      </div>
      {collapsed ? (
        <p className="mt-2 text-xs text-text-secondary">
          {completed >= 3 ? "全部完成" : "继续完成剩余步骤"}
        </p>
      ) : (
      <div className="mt-3 divide-y divide-border">
        <QuickStartStep
          number={1}
          title="添加模型来源"
          description="接入订阅账号、Provider 账号或 API Key。"
          complete={providerCount > 0}
          action={
            <Link
              href="/providers"
              className="inline-flex rounded-lg bg-accent px-3 py-1.5 text-sm font-medium text-white"
            >
              {providerCount > 0 ? "管理供应商" : "添加供应商"}
            </Link>
          }
        />
        <QuickStartStep
          number={2}
          title="接入一个 Agent"
          description={
            agents.length
              ? `已发现 ${agents.length} 个本地 Agent。`
              : "扫描本机 Claude Code、Codex、Gemini CLI 等 Agent。"
          }
          complete={agents.length > 0}
          action={
            <div className="flex flex-wrap gap-1.5">
              {visibleAgents.map((agent) => {
                const configured = agent.configuration_ready && Boolean(agent.binding);
                return (
                  <button
                    key={agent.id}
                    type="button"
                    onClick={() => onSelectAgent?.(agent.id)}
                    aria-label={`${agent.name}：${configured ? "已配置" : "未配置"}`}
                    title={configured ? "已配置" : "未配置"}
                    className="inline-flex items-center gap-1 rounded-full border border-border px-2.5 py-1 text-xs text-text-secondary hover:bg-sidebar"
                  >
                    <span className={`h-1.5 w-1.5 rounded-full ${configured ? "bg-emerald-500" : "bg-amber-500"}`} />
                    {agent.name}
                  </button>
                );
              })}
              {agents.length > visibleAgents.length && (
                <a
                  href="#external-agents"
                  className="rounded-full border border-border px-2.5 py-1 text-xs text-text-secondary hover:bg-sidebar"
                >
                  还有 {agents.length - visibleAgents.length} 个
                </a>
              )}
              {agents.length === 0 && (
                <span className="text-xs text-text-secondary">下方“外部 Agent 平台”可重新发现。</span>
              )}
            </div>
          }
        />
        <QuickStartStep
          number={3}
          title="设置路由（可选）"
          description={skippedOptional ? "已跳过；可随时补配。" : "把请求分发给合适的模型，并在失败时自动切换。"}
          complete={groups > 0 || skippedOptional}
          optional
          action={
            <div className="flex gap-1.5">
              {!groups && !skippedOptional && (
                <button
                  type="button"
                  onClick={skipOptional}
                  className="rounded-lg border border-border px-3 py-1.5 text-sm text-text-secondary hover:bg-sidebar"
                >
                  跳过
                </button>
              )}
              <Link
                href="/routing-groups"
                className="rounded-lg border border-border px-3 py-1.5 text-sm hover:bg-sidebar"
              >
                {groups > 0 ? `管理 ${groups} 个路由组` : "创建路由组"}
              </Link>
            </div>
          }
        />
      </div>
      )}
    </div>
  );
}

function QuickStartStep({
  number,
  title,
  description,
  complete,
  optional,
  action,
}: {
  number: number;
  title: string;
  description: string;
  complete: boolean;
  optional?: boolean;
  action: ReactNode;
}) {
  return (
    <div className="grid gap-3 py-3 sm:grid-cols-[32px_minmax(0,1fr)_auto] sm:items-center">
      <span
        className={`flex h-6 w-6 items-center justify-center rounded-full border text-xs ${
          complete
            ? "border-emerald-500 bg-emerald-500 text-white"
            : "border-border text-text-secondary"
        }`}
      >
        {complete ? "✓" : number}
      </span>
      <div>
        <p className="text-sm font-medium">
          {title}
          {optional && <span className="ml-1 rounded bg-sidebar px-1 py-0.5 text-[10px] font-normal text-text-secondary">可跳过</span>}
        </p>
        <p className="mt-0.5 text-xs text-text-secondary">{description}</p>
      </div>
      {action}
    </div>
  );
}
