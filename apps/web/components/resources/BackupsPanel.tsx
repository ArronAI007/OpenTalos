"use client";

import type { AgentBackup } from "@/lib/agent-platform-api";

export function BackupsPanel({
  backups,
  busy,
  onRestore,
  onExport,
  onImport,
}: {
  backups: AgentBackup[] | null;
  busy: boolean;
  onRestore: (backupId: string, agentName: string) => void;
  onExport: () => void;
  onImport: (file: File) => void;
}) {
  if (backups === null) {
    return (
      <div className="mb-4 rounded-lg border border-border bg-surface px-4 py-3 text-sm text-text-secondary">
        正在读取备份…
      </div>
    );
  }

  const groups = new Map<string, { name: string; items: AgentBackup[] }>();
  for (const backup of backups) {
    const group = groups.get(backup.agent_id) ?? {
      name: backup.agent_name,
      items: [],
    };
    group.items.push(backup);
    groups.set(backup.agent_id, group);
  }

  return (
    <div className="mb-4 rounded-lg border border-border bg-surface p-4">
      <div className="flex flex-wrap items-start justify-between gap-2">
        <div>
          <h2 className="text-sm font-medium">备份与恢复</h2>
          <p className="mt-1 text-xs text-text-secondary">
            每次写入 Agent 配置前都会保留一个版本，最多 30 份/路径。恢复会覆盖当前文件。
          </p>
          <p className="mt-1 text-xs text-text-secondary">
            导出文件包含 Agent 配置原文，请妥善保存；跨设备导入会把归档中的原 home 前缀替换为当前 home。
          </p>
        </div>
        <div className="flex gap-2">
          <button
            type="button"
            disabled={busy}
            onClick={onExport}
            className="rounded-lg border border-border px-3 py-1.5 text-xs hover:bg-sidebar disabled:opacity-40"
          >
            导出归档
          </button>
          <label className="cursor-pointer rounded-lg border border-border px-3 py-1.5 text-xs hover:bg-sidebar">
            导入归档
            <input
              type="file"
              accept="application/json,.json"
              className="hidden"
              disabled={busy}
              onChange={(event) => {
                const file = event.target.files?.[0];
                event.target.value = "";
                if (file) onImport(file);
              }}
            />
          </label>
        </div>
      </div>
      {groups.size === 0 ? (
        <p className="py-3 text-sm text-text-secondary">还没有备份。</p>
      ) : (
        <div className="mt-3 divide-y divide-border border-y border-border">
          {[...groups.entries()].map(([agentId, group]) => (
            <div key={agentId} className="py-3">
              <p className="mb-2 text-sm font-medium">{group.name}</p>
              <div className="space-y-2">
                {group.items.map((item) => (
                  <div
                    key={item.id}
                    className="flex flex-wrap items-center gap-2 text-xs text-text-secondary"
                  >
                    <span className="rounded-full bg-sidebar px-2 py-0.5">
                      {item.kind === "snapshot" ? "托管前快照" : "历史备份"}
                    </span>
                    <span
                      className="min-w-0 flex-1 truncate font-mono"
                      title={item.path}
                    >
                      {item.path}
                      {!item.existed && "（文件原本不存在）"}
                    </span>
                    <span className="tabular-nums">
                      {new Date(item.created_at).toLocaleString("zh-CN")}
                    </span>
                    <button
                      type="button"
                      disabled={busy}
                      onClick={() => onRestore(item.id, group.name)}
                      className="rounded-lg border border-border px-2 py-1 hover:bg-sidebar disabled:opacity-40"
                    >
                      恢复
                    </button>
                  </div>
                ))}
              </div>
            </div>
          ))}
        </div>
      )}
    </div>
  );
}
