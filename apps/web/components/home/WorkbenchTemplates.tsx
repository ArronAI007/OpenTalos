"use client";

import { WORKBENCH_CATEGORIES, type WorkbenchCategory, type WorkbenchTemplate } from "@/lib/workbench-templates";

export function WorkbenchCategories({
  categories = WORKBENCH_CATEGORIES,
  activeId,
  onChange,
}: {
  categories?: WorkbenchCategory[];
  activeId: string;
  onChange: (id: string) => void;
}) {
  return (
    <div
      role="tablist"
      aria-label="任务场景"
      className="flex items-center gap-2 overflow-x-auto px-4 pb-1 [scrollbar-width:none] [&::-webkit-scrollbar]:hidden"
    >
      {categories.map((category) => (
        <button
          key={category.id}
          type="button"
          role="tab"
          aria-selected={activeId === category.id}
          onClick={() => onChange(category.id)}
          className={`shrink-0 rounded-full px-4 py-1.5 text-sm transition-colors ${
            activeId === category.id
              ? "bg-text font-medium text-white"
              : "border border-border bg-surface text-text-secondary hover:border-text-secondary hover:text-text"
          }`}
        >
          {category.title}
        </button>
      ))}
    </div>
  );
}

export function WorkbenchSuggestions({
  category,
  onPick,
  onStart,
}: {
  category: WorkbenchCategory;
  onPick: (template: WorkbenchTemplate) => void;
  onStart?: (template: WorkbenchTemplate) => void;
}) {
  return (
    <div className="w-full px-4">
      <div className="mb-2 flex items-center justify-between">
        <p className="text-xs font-medium text-text-secondary">试试这些</p>
        <span className="text-[11px] text-text-secondary">点击填入，可继续修改</span>
      </div>
      <div className="flex flex-col items-start gap-2">
        {category.templates.map((template) => (
          <div
            key={template.id}
            className="flex max-w-full items-center gap-1 rounded-full border border-border bg-surface pl-4 pr-1.5 text-sm transition-colors hover:border-text-secondary"
          >
            <button
              type="button"
              aria-label={`填入：${template.example}`}
              onClick={() => onPick(template)}
              className="flex min-w-0 items-center gap-2 py-2 text-left text-text-secondary hover:text-text"
              title={template.description}
            >
              <span className="truncate">{template.example}</span>
              <span aria-hidden="true" className="text-text-secondary">↗</span>
            </button>
            {onStart && (
              <button
                type="button"
                aria-label={`直接开始：${template.example}`}
                title="直接开始"
                onClick={() => onStart(template)}
                className="rounded-full px-2 py-1 text-xs text-text-secondary hover:bg-sidebar hover:text-text"
              >
                开始
              </button>
            )}
          </div>
        ))}
      </div>
    </div>
  );
}
