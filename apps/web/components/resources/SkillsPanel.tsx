"use client";

import { SparklesIcon } from "@/components/ui/icons";
import { EmptyState } from "@/components/ui/ManagementPage";
import type { SkillsResponse } from "@/lib/api";

export function SkillsPanel({
  skills,
  query,
  onToggle,
  onImport,
}: {
  skills: SkillsResponse["skills"];
  query: string;
  onToggle: (name: string, added: boolean) => Promise<void>;
  onImport: (name: string) => Promise<void>;
}) {
  const filtered = skills.filter(
    (skill) =>
      !query ||
      `${skill.name} ${skill.description} ${skill.tags.join(" ")}`
        .toLowerCase()
        .includes(query)
  );
  if (filtered.length === 0) {
    return <EmptyState title="没有匹配的技能" />;
  }
  return (
    <div className="grid gap-2 md:grid-cols-2 xl:grid-cols-3">
      {filtered.map((skill) => (
        <div
          key={skill.name}
          className="rounded-lg border border-border bg-surface p-4"
        >
          <div className="flex items-start gap-2">
            <SparklesIcon
              width={16}
              height={16}
              className="mt-0.5 text-text-secondary"
            />
            <div className="min-w-0 flex-1">
              <p className="truncate text-sm font-medium">{skill.name}</p>
              <p className="mt-1 line-clamp-2 text-xs text-text-secondary">
                <span data-no-i18n>{skill.description}</span>
              </p>
            </div>
          </div>
          <div className="mt-3 flex flex-wrap gap-2">
            <button
              type="button"
              aria-pressed={skill.added}
              onClick={() => void onToggle(skill.name, skill.added)}
              className={`rounded-md border px-2 py-1 text-xs ${
                skill.added
                  ? "border-emerald-500/30 bg-emerald-500/10 text-emerald-600"
                  : "border-border text-text-secondary hover:bg-sidebar"
              }`}
            >
              {skill.added ? "移除" : "添加"}
            </button>
            <button
              type="button"
              onClick={() => void onImport(skill.name)}
              className="rounded-md border border-border px-2 py-1 text-xs text-text-secondary hover:bg-sidebar"
            >
              导入资源库
            </button>
          </div>
        </div>
      ))}
    </div>
  );
}
