"use client";

import { modelConfigLabel, useModelConfig } from "@/lib/use-model-config";

export function TopBar() {
  const { status, modelName } = useModelConfig();

  return (
    <header className="hidden items-center justify-end border-b border-border px-4 py-2.5 md:flex">
      <span className="text-xs text-text-secondary">{modelConfigLabel(status, modelName)}</span>
    </header>
  );
}
