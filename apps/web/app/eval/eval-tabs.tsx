"use client";

import Link from "next/link";

export type EvalTabKey = "benchmark" | "custom" | "training" | "llm";

const TABS: Array<{ key: EvalTabKey; href: string; label: string }> = [
  { key: "benchmark", href: "/eval", label: "标准评估集" },
  { key: "llm", href: "/eval?scope=llm", label: "纯大模型" },
  { key: "custom", href: "/eval?scope=custom", label: "自定义任务" },
  { key: "training", href: "/eval?scope=agentrl", label: "训练前后评估" },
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
