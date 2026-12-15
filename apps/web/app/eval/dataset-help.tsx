"use client";

import { useRef, useState } from "react";
import { createPortal } from "react-dom";

import type { AgentEvalBenchmark } from "@/lib/agenteval-api";

const PANEL_WIDTH = 340;

/**
 * "?" help mark next to a benchmark name. Its popover carries the dataset
 * explanation (description, scoring method, dataset source/license/notes).
 * Rendered through a portal so the scrollable benchmark list does not clip it.
 */
export function DatasetHelp({ benchmark }: { benchmark: AgentEvalBenchmark }) {
  const buttonRef = useRef<HTMLButtonElement>(null);
  const [position, setPosition] = useState<{ top: number; left: number } | null>(
    null
  );

  const show = () => {
    const rect = buttonRef.current?.getBoundingClientRect();
    if (!rect) return;
    const left = Math.max(
      8,
      Math.min(rect.left, window.innerWidth - PANEL_WIDTH - 8)
    );
    setPosition({ top: rect.bottom + 6, left });
  };
  const hide = () => setPosition(null);

  const open = position !== null;

  return (
    <span
      className="relative inline-flex shrink-0"
      onMouseEnter={show}
      onMouseLeave={hide}
    >
      <button
        ref={buttonRef}
        type="button"
        aria-label={`${benchmark.name} 数据集说明`}
        aria-expanded={open}
        onClick={(event) => {
          event.stopPropagation();
          if (open) hide();
          else show();
        }}
        onFocus={show}
        onBlur={hide}
        className="flex h-4 w-4 items-center justify-center rounded-full border border-border text-[10px] leading-none text-text-secondary hover:bg-sidebar hover:text-text"
      >
        ?
      </button>
      {open &&
        typeof document !== "undefined" &&
        createPortal(
          <span
            role="tooltip"
            style={{
              position: "fixed",
              top: position.top,
              left: position.left,
              width: PANEL_WIDTH,
            }}
            className="pointer-events-none z-50 block space-y-1 rounded-lg border border-border bg-surface p-3 text-left text-xs font-normal text-text shadow-lg"
          >
            <span className="block text-sm font-medium">{benchmark.name}</span>
            {benchmark.description && (
              <span className="block text-text-secondary">
                {benchmark.description}
              </span>
            )}
            <span className="block">
              <span className="text-text-secondary">评分方式：</span>
              {benchmark.scoring}
              {benchmark.score_method ? `（${benchmark.score_method}）` : ""}
              {benchmark.metric ? ` · 指标 ${benchmark.metric}` : ""}
            </span>
            {(benchmark.dataset_label || benchmark.remote_dataset) && (
              <span className="block">
                <span className="text-text-secondary">数据集：</span>
                {benchmark.dataset_label ?? benchmark.remote_dataset}
                {benchmark.dataset_license
                  ? ` · ${benchmark.dataset_license}`
                  : ""}
              </span>
            )}
            {benchmark.dataset_note && (
              <span className="block text-text-secondary">
                {benchmark.dataset_note}
              </span>
            )}
            <span className="block truncate text-text-secondary">
              来源：{benchmark.source_url}
            </span>
          </span>,
          document.body
        )}
    </span>
  );
}
