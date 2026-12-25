"use client";

import { modelConfigLabel, useModelConfig } from "@/lib/use-model-config";

export function TopBar() {
  const { status, modelName } = useModelConfig();

  return (
    <header className="hidden items-center justify-end gap-2 border-b border-border px-4 py-2.5 md:flex">
      {status === "configured" && (
        <span
          title="默认按路由与故障转移自动选择模型"
          className="rounded-full border border-border bg-surface px-2 py-0.5 text-[11px] text-text-secondary"
        >
          自动模式
        </span>
      )}
      <span className="text-xs text-text-secondary">{modelConfigLabel(status, modelName)}</span>
    </header>
  );
}
