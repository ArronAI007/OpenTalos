"use client";

import { ServerIcon } from "@/components/ui/icons";
import { EmptyState } from "@/components/ui/ManagementPage";
import type { MCPServer } from "@/lib/mcp-api";

export function MCPPanel({
  servers,
  query,
  onToggle,
  onImport,
}: {
  servers: MCPServer[];
  query: string;
  onToggle: (server: MCPServer) => Promise<void>;
  onImport: (server: MCPServer) => Promise<void>;
}) {
  const filtered = servers.filter(
    (server) =>
      !query ||
      `${server.name} ${server.transport} ${server.cached_tools
        .map((tool) => tool.name)
        .join(" ")}`
        .toLowerCase()
        .includes(query)
  );
  if (filtered.length === 0) {
    return (
      <EmptyState
        title="没有匹配的 MCP Server"
        description="可在完整 MCP 页面添加连接。"
      />
    );
  }
  return (
    <div className="divide-y divide-border border-y border-border">
      {filtered.map((server) => (
        <div key={server.id} className="flex flex-wrap items-center gap-3 py-3">
          <ServerIcon width={16} height={16} className="text-text-secondary" />
          <div className="min-w-0 flex-1">
            <p className="text-sm font-medium">{server.name}</p>
            <p className="mt-0.5 text-xs text-text-secondary">
              {server.transport} · {server.cached_tools.length} 个工具
            </p>
          </div>
          <button
            type="button"
            role="switch"
            aria-checked={server.enabled}
            aria-label={`${server.name} ${server.enabled ? "已启用" : "已停用"}`}
            onClick={() => void onToggle(server)}
            className={`rounded-lg border px-2 py-1 text-xs ${
              server.enabled
                ? "border-emerald-500/30 text-emerald-600"
                : "border-border text-text-secondary"
            }`}
          >
            {server.enabled ? "已启用" : "已停用"}
          </button>
          <button
            type="button"
            onClick={() => void onImport(server)}
            className="rounded-lg border border-border px-2 py-1 text-xs hover:bg-sidebar"
          >
            导入资源库
          </button>
        </div>
      ))}
    </div>
  );
}
