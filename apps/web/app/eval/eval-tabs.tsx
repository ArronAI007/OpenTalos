"use client";

import Link from "next/link";

export type EvalTabKey = "agent" | "llm";

const TABS: Array<{ key: EvalTabKey; href: string; label: string }> = [
  { key: "llm", href: "/eval?scope=llm", label: "大模型评估" },
  { key: "agent", href: "/eval", label: "Agent 评估" },
];

export function EvalTabs({ active }: { active: EvalTabKey }) {
  return (
    <nav aria-label="评估视图" className="flex flex-wrap gap-2 text-sm">
      {TABS.map((tab) => (
        <Link
          key={tab.key}
          href={tab.href}
          className={`rounded-full border px-3 py-1.5 ${
            active === tab.key
              ? "border-text bg-text text-white"
              : "border-border hover:bg-sidebar"
          }`}
        >
          {tab.label}
        </Link>
      ))}
    </nav>
  );
}
