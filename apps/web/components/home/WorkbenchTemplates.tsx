"use client";

import { WORKBENCH_TEMPLATES, type WorkbenchTemplate } from "@/lib/workbench-templates";

export function WorkbenchTemplates({
  onPick,
}: {
  onPick: (template: WorkbenchTemplate) => void;
}) {
  return (
    <section aria-label="场景模板" className="mx-auto w-full max-w-3xl px-4">
      <div className="mb-2 flex items-center justify-between">
        <p className="text-xs font-medium text-text-secondary">场景模板</p>
        <span className="text-[11px] text-text-secondary">点击填入，可继续修改</span>
      </div>
      <div className="grid gap-2 sm:grid-cols-2 lg:grid-cols-3">
        {WORKBENCH_TEMPLATES.map((template) => (
          <button
            key={template.id}
            type="button"
            onClick={() => onPick(template)}
            className="group flex flex-col items-start gap-1 rounded-xl border border-border bg-surface p-3 text-left transition-colors hover:border-text-secondary hover:bg-sidebar/60"
          >
            <span className={`rounded-md px-1.5 py-0.5 text-[11px] font-medium ${template.accent}`}>
              {template.title}
            </span>
            <span className="text-xs leading-5 text-text-secondary">{template.description}</span>
          </button>
        ))}
      </div>
    </section>
  );
}
