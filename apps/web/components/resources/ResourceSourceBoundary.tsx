"use client";

import type { ReactNode } from "react";

import {
  RESOURCE_SOURCE_LABELS,
  type ResourceSourceId,
  type ResourceSourceState,
} from "./resource-types";

export function ResourceSourceBoundary({
  sources,
  states,
  onRetry,
  children,
}: {
  sources: ResourceSourceId[];
  states: Record<ResourceSourceId, ResourceSourceState>;
  onRetry: (source: ResourceSourceId) => void;
  children: ReactNode;
}) {
  const failed = sources.filter((source) => states[source].status === "error");
  const ready = sources.filter((source) => states[source].status === "ready");
  const loading = sources.filter((source) => states[source].status === "loading");

  if (loading.length > 0) {
    return (
      <div className="rounded-lg border border-border bg-surface px-4 py-6 text-sm text-text-secondary">
        正在加载…
      </div>
    );
  }

  if (ready.length === 0 && failed.length > 0) {
    return (
      <div className="rounded-lg border border-red-300 bg-red-50 p-4 text-sm text-red-700">
        <p>这部分数据加载失败，尚未显示为空。</p>
        <ul className="mt-2 space-y-1 text-xs">
          {failed.map((source) => (
            <li key={source}>
              {RESOURCE_SOURCE_LABELS[source]}：{states[source].error}
            </li>
          ))}
        </ul>
        <div className="mt-2 flex flex-wrap gap-2">
          {failed.map((source) => (
            <button
              key={source}
              type="button"
              onClick={() => onRetry(source)}
              className="rounded border border-red-300 bg-white px-2 py-1 text-xs"
            >
              重试{RESOURCE_SOURCE_LABELS[source]}
            </button>
          ))}
        </div>
      </div>
    );
  }

  return (
    <>
      {failed.length > 0 && (
        <div className="mb-3 rounded-lg border border-amber-300 bg-amber-50 p-3 text-xs text-amber-900">
          <p>部分数据加载失败，当前显示已成功加载的内容。</p>
          <ul className="mt-2 space-y-1">
            {failed.map((source) => (
              <li key={source}>
                {RESOURCE_SOURCE_LABELS[source]}：{states[source].error}
              </li>
            ))}
          </ul>
          <div className="mt-2 flex flex-wrap gap-2">
            {failed.map((source) => (
              <button
                key={source}
                type="button"
                onClick={() => onRetry(source)}
                className="rounded border border-amber-400 bg-white px-2 py-0.5"
              >
                重试{RESOURCE_SOURCE_LABELS[source]}
              </button>
            ))}
          </div>
        </div>
      )}
      {children}
    </>
  );
}
