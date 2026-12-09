"use client";

import { useEffect, useRef, useState } from "react";

import {
  getAgentLibraryItem,
  type AgentLibraryItem,
  type AgentLibraryKind,
  type AgentLocalResource,
  type AgentPlatformAgent,
} from "@/lib/agent-platform-api";
import { useFocusTrap } from "@/lib/focus-trap";
import { displayResourceContent } from "@/lib/resource-sections";
import { ConfirmActionDialog } from "@/components/ui/ConfirmActionDialog";
import { TrashIcon } from "@/components/ui/icons";
import { EmptyState } from "@/components/ui/ManagementPage";

export function LibraryResourcePanel({
  kind,
  query,
  localResources,
  libraryItems,
  agents,
  onCreate,
  onUpdate,
  onMove,
  onDelete,
  onApply,
  onRemove,
  onApplyMany,
  onError,
}: {
  kind: AgentLibraryKind;
  query: string;
  localResources: AgentLocalResource[];
  libraryItems: AgentLibraryItem[];
  agents: AgentPlatformAgent[];
  onCreate: (name: string, content: string) => Promise<AgentLibraryItem>;
  onUpdate: (
    itemId: string,
    name: string,
    content: string
  ) => Promise<AgentLibraryItem>;
  onMove: (itemId: string, direction: "up" | "down") => Promise<void>;
  onDelete: (itemId: string) => Promise<void>;
  onApply: (agentId: string, itemId: string) => Promise<void>;
  onRemove: (agentId: string, itemId: string) => Promise<void>;
  onApplyMany: (itemId: string, agentIds: string[]) => Promise<void>;
  onError: (message: string) => void;
}) {
  const canImportLocal = [
    "instructions",
    "subagents",
    "commands",
    "skills",
  ].includes(kind);
  const compatibleAgents = agents.filter((agent) =>
    Boolean(agent.resource_paths[kind])
  );
  const [adding, setAdding] = useState(false);
  const [name, setName] = useState("");
  const [content, setContent] = useState("");
  const [editingId, setEditingId] = useState<string | null>(null);
  const [editName, setEditName] = useState("");
  const [editContent, setEditContent] = useState("");
  const [importConflict, setImportConflict] = useState<{
    local: AgentLocalResource;
    existing: AgentLibraryItem;
  } | null>(null);
  const [pendingDelete, setPendingDelete] = useState<AgentLibraryItem | null>(
    null
  );
  const [busy, setBusy] = useState(false);
  const importDialogRef = useRef<HTMLDivElement>(null);
  useFocusTrap(importDialogRef, importConflict !== null);

  useEffect(() => {
    if (!importConflict) return;
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.isComposing || event.key !== "Escape" || busy) return;
      setImportConflict(null);
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [busy, importConflict]);

  const local = localResources.filter(
    (item) =>
      !query ||
      `${item.name} ${item.description} ${item.agent_name} ${item.path}`
        .toLowerCase()
        .includes(query)
  );
  const managed = libraryItems.filter(
    (item) =>
      !query ||
      `${item.name} ${kind === "env" ? "" : item.content}`
        .toLowerCase()
        .includes(query)
  );

  const run = async (action: () => Promise<void>) => {
    setBusy(true);
    try {
      await action();
      return true;
    } catch (reason) {
      onError(reason instanceof Error ? reason.message : "资源操作失败");
      return false;
    } finally {
      setBusy(false);
    }
  };

  const beginEdit = (item: AgentLibraryItem) => {
    void run(async () => {
      const nextContent = item.content_encrypted
        ? (await getAgentLibraryItem(item.id, { revealSecret: true })).content
        : item.content;
      setEditingId(item.id);
      setEditName(item.name);
      setEditContent(nextContent);
    });
  };

  const saveEdit = (item: AgentLibraryItem) =>
    run(async () => {
      await onUpdate(item.id, editName.trim(), editContent);
      const agentIds = item.bindings.map((binding) => binding.agent_id);
      if (agentIds.length > 0) {
        await onApplyMany(item.id, agentIds);
      }
      setEditingId(null);
    });

  const importLocal = (item: AgentLocalResource) => {
    const existing = libraryItems.find((entry) => entry.name === item.name);
    if (existing) {
      setImportConflict({ local: item, existing });
      return;
    }
    void run(async () => {
      await onCreate(item.name, item.content);
    });
  };

  const overwriteWithLocal = () => {
    if (!importConflict) return;
    void run(async () => {
      const { local: localItem, existing } = importConflict;
      await onUpdate(existing.id, existing.name, localItem.content);
      const agentIds = existing.bindings.map((binding) => binding.agent_id);
      if (agentIds.length > 0) {
        await onApplyMany(existing.id, agentIds);
      }
      setImportConflict(null);
    });
  };

  const importAsCopy = () => {
    if (!importConflict) return;
    void run(async () => {
      const nextName = uniqueLibraryName(
        importConflict.local.name,
        libraryItems.map((item) => item.name)
      );
      await onCreate(nextName, importConflict.local.content);
      setImportConflict(null);
    });
  };

  const confirmDelete = () => {
    if (!pendingDelete) return;
    void run(async () => {
      await onDelete(pendingDelete.id);
      setPendingDelete(null);
    });
  };

  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-center gap-2">
        <button
          type="button"
          onClick={() => setAdding((current) => !current)}
          className="rounded-lg border border-border px-3 py-1.5 text-sm hover:bg-sidebar"
        >
          + 添加
        </button>
      </div>

      {adding && (
        <div className="grid gap-2 border-y border-border py-3">
          <input
            value={name}
            onChange={(event) => setName(event.target.value)}
            placeholder="资源名称"
            className="rounded-lg border border-border px-3 py-1.5 text-sm"
          />
          <textarea
            value={content}
            onChange={(event) => setContent(event.target.value)}
            placeholder={
              kind === "env"
                ? "每行一个 KEY=VALUE，例如 OPENAI_API_KEY=sk-..."
                : kind === "hooks"
                  ? '一个或多个 Hook JSON，例如 {"event":"PostToolUse","command":"echo done"}'
                  : "资源内容"
            }
            rows={6}
            className="rounded-lg border border-border px-3 py-2 font-mono text-xs"
          />
          {kind === "env" && (
            <p className="text-xs text-amber-700">
              环境变量包含敏感值；资源库使用本地密钥加密保存，列表会遮罩，应用时会以明文写入 Agent 配置文件。
            </p>
          )}
          <button
            type="button"
            disabled={busy || !name.trim() || !content.trim()}
            onClick={() =>
              void run(async () => {
                await onCreate(name.trim(), content);
                setName("");
                setContent("");
                setAdding(false);
              })
            }
            className="justify-self-start rounded-lg bg-text px-3 py-1.5 text-sm text-white disabled:opacity-40"
          >
            保存资源
          </button>
        </div>
      )}

      {local.length === 0 && managed.length === 0 ? (
        <EmptyState
          title="还没有资源"
          description="本机 Agent 中未发现该类型资源，可以在这里添加托管资源。"
        />
      ) : (
        <div className="space-y-5">
          {local.length > 0 && (
            <section>
              <h3 className="mb-2 text-xs font-medium text-text-secondary">
                本机资源
              </h3>
              <div className="divide-y divide-border border-y border-border">
                {local.map((item) => (
                  <details key={item.id} className="py-3">
                    <summary className="cursor-pointer list-none">
                      <div className="flex flex-wrap items-center gap-2">
                        <span
                          data-no-i18n
                          className="text-sm font-medium"
                        >
                          {item.name}
                        </span>
                        <span className="rounded-full bg-sidebar px-2 py-0.5 text-[11px] text-text-secondary">
                          {item.agent_name}
                        </span>
                        <span className="min-w-0 flex-1 truncate text-right text-[11px] text-text-secondary">
                          {item.path}
                        </span>
                        {canImportLocal && (
                          <button
                            type="button"
                            disabled={busy}
                            onClick={(event) => {
                              event.preventDefault();
                              importLocal(item);
                            }}
                            className="rounded-lg border border-border px-2 py-1 text-xs hover:bg-sidebar disabled:opacity-40"
                          >
                            导入到资源库
                          </button>
                        )}
                      </div>
                      <p className="mt-1 truncate text-xs text-text-secondary">
                        <span data-no-i18n>{item.description}</span>
                      </p>
                    </summary>
                    <pre className="mt-3 max-h-72 overflow-auto whitespace-pre-wrap rounded-lg bg-sidebar p-3 text-xs">
                      <span data-no-i18n>{item.content}</span>
                    </pre>
                  </details>
                ))}
              </div>
            </section>
          )}

          {managed.length > 0 && (
            <section>
              <h3 className="mb-2 text-xs font-medium text-text-secondary">
                OpenTalos 托管资源
              </h3>
              <div className="divide-y divide-border border-y border-border">
                {managed.map((item) => {
                  const editing = editingId === item.id;
                  return (
                    <div key={item.id} className="py-3">
                      <div className="flex flex-wrap items-center gap-2">
                        <div className="min-w-0 flex-1">
                          <p
                            data-no-i18n
                            className="truncate text-sm font-medium"
                          >
                            {item.name}
                          </p>
                          <p className="mt-0.5 truncate text-xs text-text-secondary">
                            <span data-no-i18n>
                              {displayResourceContent(kind, item.content)}
                            </span>
                          </p>
                        </div>
                        <button
                          type="button"
                          disabled={busy}
                          aria-label={`上移资源 ${item.name}`}
                          title="上移"
                          onClick={() =>
                            void run(() => onMove(item.id, "up"))
                          }
                          className="rounded-lg border border-border px-2 py-1 text-xs hover:bg-sidebar disabled:opacity-40"
                        >
                          ↑
                        </button>
                        <button
                          type="button"
                          disabled={busy}
                          aria-label={`下移资源 ${item.name}`}
                          title="下移"
                          onClick={() =>
                            void run(() => onMove(item.id, "down"))
                          }
                          className="rounded-lg border border-border px-2 py-1 text-xs hover:bg-sidebar disabled:opacity-40"
                        >
                          ↓
                        </button>
                        <button
                          type="button"
                          disabled={busy}
                          onClick={() => beginEdit(item)}
                          className="rounded-lg border border-border px-2 py-1 text-xs hover:bg-sidebar disabled:opacity-40"
                        >
                          编辑
                        </button>
                        <button
                          type="button"
                          disabled={busy}
                          aria-label={`删除资源 ${item.name}`}
                          onClick={() => setPendingDelete(item)}
                          className="rounded-lg p-1.5 text-text-secondary hover:bg-sidebar hover:text-red-500"
                        >
                          <TrashIcon width={14} height={14} />
                        </button>
                      </div>

                      {compatibleAgents.length > 0 && (
                        <div className="mt-2 flex flex-wrap items-center gap-3 text-xs text-text-secondary">
                          <span>应用给：</span>
                          {compatibleAgents.map((agent) => {
                            const applied = item.bindings.some(
                              (binding) => binding.agent_id === agent.id
                            );
                            return (
                              <label
                                key={agent.id}
                                className="flex items-center gap-1.5"
                              >
                                <input
                                  type="checkbox"
                                  checked={applied}
                                  disabled={busy}
                                  onChange={() =>
                                    void run(() =>
                                      applied
                                        ? onRemove(agent.id, item.id)
                                        : onApply(agent.id, item.id)
                                    )
                                  }
                                />
                                {agent.name}
                              </label>
                            );
                          })}
                        </div>
                      )}

                      {editing && (
                        <div className="mt-3 grid gap-2 rounded-lg border border-border bg-sidebar/50 p-3">
                          <input
                            value={editName}
                            onChange={(event) => setEditName(event.target.value)}
                            className="rounded-lg border border-border px-3 py-1.5 text-sm"
                            placeholder="资源名称"
                          />
                          <textarea
                            value={editContent}
                            onChange={(event) =>
                              setEditContent(event.target.value)
                            }
                            rows={8}
                            className="rounded-lg border border-border px-3 py-2 font-mono text-xs"
                          />
                          {kind === "env" && (
                            <p className="text-xs text-amber-700">
                              当前为编辑模式，值仅在此处显示。保存会同步到已选 Agent。
                            </p>
                          )}
                          <div className="flex gap-2">
                            <button
                              type="button"
                              disabled={
                                busy || !editName.trim() || !editContent.trim()
                              }
                              onClick={() => void saveEdit(item)}
                              className="rounded-lg bg-text px-3 py-1.5 text-sm text-white disabled:opacity-40"
                            >
                              保存并同步已应用的 Agent
                            </button>
                            <button
                              type="button"
                              disabled={busy}
                              onClick={() => setEditingId(null)}
                              className="rounded-lg border border-border px-3 py-1.5 text-sm hover:bg-sidebar disabled:opacity-40"
                            >
                              取消
                            </button>
                          </div>
                        </div>
                      )}
                    </div>
                  );
                })}
              </div>
            </section>
          )}
        </div>
      )}

      {importConflict && (
        <div className="fixed inset-0 z-50 flex items-center justify-center px-4">
          <div
            className="absolute inset-0 bg-black/50"
            onClick={() => {
              if (!busy) setImportConflict(null);
            }}
            aria-hidden="true"
          />
          <div
            ref={importDialogRef}
            role="dialog"
            aria-modal="true"
            aria-labelledby="resource-import-conflict-title"
            aria-describedby="resource-import-conflict-description"
            className="relative z-10 w-full max-w-lg rounded-xl bg-surface p-5 shadow-2xl"
          >
            <h2
              id="resource-import-conflict-title"
              className="text-sm font-semibold"
            >
              资源库已有同名资源
            </h2>
            <p
              id="resource-import-conflict-description"
              className="mt-1 text-sm text-text-secondary"
            >
              本机资源 <code>{importConflict.local.name}</code> 与资源库条目同名。
            </p>
            <div className="mt-3 rounded-lg border border-border bg-sidebar/60 p-3 text-xs text-text-secondary">
              <p className="mb-1 font-medium text-text">本机内容</p>
              <p className="line-clamp-3 whitespace-pre-wrap">
                {displayResourceContent(kind, importConflict.local.content) ||
                  "（空）"}
              </p>
              <p className="mt-3 mb-1 font-medium text-text">资源库内容</p>
              <p className="line-clamp-3 whitespace-pre-wrap">
                {displayResourceContent(kind, importConflict.existing.content) ||
                  "（空）"}
              </p>
            </div>
            <div className="mt-4 flex flex-wrap justify-end gap-2">
              <button
                type="button"
                disabled={busy}
                onClick={() => setImportConflict(null)}
                className="rounded-lg border border-border px-3 py-1.5 text-sm hover:bg-sidebar disabled:opacity-40"
              >
                保留资源库
              </button>
              <button
                type="button"
                disabled={busy}
                onClick={importAsCopy}
                className="rounded-lg border border-border px-3 py-1.5 text-sm hover:bg-sidebar disabled:opacity-40"
              >
                另存为副本
              </button>
              <button
                type="button"
                disabled={busy}
                onClick={overwriteWithLocal}
                className="rounded-lg bg-text px-3 py-1.5 text-sm text-white disabled:opacity-40"
              >
                用本机内容覆盖
              </button>
            </div>
          </div>
        </div>
      )}

      <ConfirmActionDialog
        open={pendingDelete !== null}
        title="删除托管资源？"
        description={
          pendingDelete?.bindings.length
            ? `将从 ${pendingDelete.bindings.length} 个已应用 Agent 的配置中移除该资源。`
            : "该资源尚未应用到 Agent，但仍会从资源库永久删除。"
        }
        confirmLabel={busy ? "删除中…" : "删除"}
        busy={busy}
        destructive
        onCancel={() => setPendingDelete(null)}
        onConfirm={confirmDelete}
      >
        {pendingDelete && (
          <div className="rounded-lg bg-sidebar px-3 py-2 text-sm">
            <p className="font-medium" data-no-i18n>
              {pendingDelete.name}
            </p>
            <p className="mt-1 text-xs text-text-secondary">
              类型：{pendingDelete.kind}
            </p>
          </div>
        )}
      </ConfirmActionDialog>
    </div>
  );
}

function uniqueLibraryName(base: string, existing: string[]): string {
  const names = new Set(existing);
  if (!names.has(base)) return base;
  for (let index = 2; index < 1000; index += 1) {
    const candidate = `${base} (${index})`;
    if (!names.has(candidate)) return candidate;
  }
  return `${base} (${Date.now()})`;
}
