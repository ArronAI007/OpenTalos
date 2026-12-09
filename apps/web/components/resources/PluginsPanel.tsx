"use client";

import Link from "next/link";

import { ExternalLinkIcon, PlugIcon } from "@/components/ui/icons";
import { EmptyState } from "@/components/ui/ManagementPage";
import type { PluginRecord } from "@/lib/m7-api";

export function PluginsPanel({
  plugins,
  query,
}: {
  plugins: PluginRecord[];
  query: string;
}) {
  const filtered = plugins.filter(
    (plugin) =>
      !query ||
      `${plugin.name} ${plugin.description} ${plugin.type} ${plugin.capabilities.join(" ")}`
        .toLowerCase()
        .includes(query)
  );

  return (
    <div className="space-y-4">
      <Link
        href="/plugins"
        className="flex items-center gap-3 rounded-lg border border-border bg-surface p-4 hover:border-text-secondary"
      >
        <PlugIcon width={17} height={17} className="text-text-secondary" />
        <div className="min-w-0 flex-1">
          <p className="text-sm font-medium">打开 OpenTalos 插件管理</p>
          <p className="mt-0.5 text-xs text-text-secondary">
            发现、安装、校验或启用扩展。
          </p>
        </div>
        <ExternalLinkIcon
          width={14}
          height={14}
          className="text-text-secondary"
        />
      </Link>

      {filtered.length === 0 ? (
        <EmptyState title="还没有安装插件" />
      ) : (
        <div className="grid gap-2 md:grid-cols-2 xl:grid-cols-3">
          {filtered.map((plugin) => (
            <div
              key={plugin.id}
              className="rounded-lg border border-border bg-surface p-4"
            >
              <div className="flex items-center gap-2">
                <PlugIcon
                  width={16}
                  height={16}
                  className="text-text-secondary"
                />
                <span className="min-w-0 flex-1 truncate text-sm font-medium">
                  {plugin.name}
                </span>
                <span className="text-[11px] text-text-secondary">
                  {plugin.version}
                </span>
              </div>
              <p className="mt-2 line-clamp-2 text-xs text-text-secondary">
                {plugin.description}
              </p>
              <p className="mt-2 text-[11px] text-text-secondary">
                {plugin.type} · {plugin.enabled ? "已启用" : "已停用"}
              </p>
            </div>
          ))}
        </div>
      )}
    </div>
  );
}
