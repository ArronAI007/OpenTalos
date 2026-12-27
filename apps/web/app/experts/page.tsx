"use client";

import { Suspense } from "react";
import { useRouter, useSearchParams } from "next/navigation";

import AgentsPage from "@/app/agents/page";
import SkillsPage from "@/app/skills/page";
import MCPPage from "@/app/mcp/page";
import { PageSkeleton } from "@/components/ui/PageSkeleton";

type ExpertsTab = "agents" | "skills" | "connectors";

const TABS: Array<{ id: ExpertsTab; label: string; hash?: string }> = [
  { id: "agents", label: "专家" },
  { id: "skills", label: "技能" },
  { id: "connectors", label: "连接器" },
];

function parseTab(value: string | null): ExpertsTab {
  return value === "skills" || value === "connectors" ? value : "agents";
}

export default function ExpertsPage() {
  return (
    <Suspense fallback={<PageSkeleton />}>
      <ExpertsPageContent />
    </Suspense>
  );
}

function ExpertsPageContent() {
  const router = useRouter();
  const params = useSearchParams();
  const tab = parseTab(params.get("tab"));

  const selectTab = (next: ExpertsTab) => {
    router.replace(`/experts?tab=${next}`, { scroll: false });
  };

  return (
    <div className="flex h-full min-h-0 flex-col">
      <header className="shrink-0 border-b border-border px-6 py-4">
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div>
            <h1 className="text-xl font-semibold">专家·技能·连接器</h1>
            <p className="mt-1 text-sm text-text-secondary">
              管理专属 Agent、可复用技能，以及 MCP 外部工具与数据源连接。
            </p>
          </div>
          <nav aria-label="专家技能连接器" className="flex gap-1 rounded-xl border border-border bg-sidebar p-0.5 text-sm">
            {TABS.map((item) => (
              <button
                key={item.id}
                type="button"
                aria-pressed={tab === item.id}
                onClick={() => selectTab(item.id)}
                className={`rounded-lg px-3 py-1.5 transition-colors ${
                  tab === item.id
                    ? "bg-surface font-medium text-text shadow-sm"
                    : "text-text-secondary hover:text-text"
                }`}
              >
                {item.label}
              </button>
            ))}
          </nav>
        </div>
      </header>
      <div className="min-h-0 flex-1 overflow-y-auto">
        {tab === "agents" && <AgentsPage />}
        {tab === "skills" && <SkillsPage />}
        {tab === "connectors" && <MCPPage />}
      </div>
    </div>
  );
}
