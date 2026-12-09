"use client";

import { useState } from "react";

import { ConfirmActionDialog } from "@/components/ui/ConfirmActionDialog";
import { TrashIcon } from "@/components/ui/icons";
import { EmptyState } from "@/components/ui/ManagementPage";
import type { Memory } from "@/lib/memory-api";

export function MemoryPanel({
  memories,
  query,
  onAdd,
  onDelete,
  onForget,
  onConsolidate,
}: {
  memories: Memory[];
  query: string;
  onAdd: (content: string, importance: number) => Promise<boolean>;
  onDelete: (id: number) => Promise<boolean>;
  onForget: (
    strategy: "importance_based" | "time_based" | "capacity_based"
  ) => Promise<void>;
  onConsolidate: () => Promise<void>;
}) {
  const [adding, setAdding] = useState(false);
  const [content, setContent] = useState("");
  const [importance, setImportance] = useState(0.5);
  const [saving, setSaving] = useState(false);
  const [deleting, setDeleting] = useState(false);
  const [pendingDelete, setPendingDelete] = useState<Memory | null>(null);
  const filtered = memories.filter(
    (memory) => !query || memory.content.toLowerCase().includes(query)
  );

  const saveMemory = async () => {
    const next = content.trim();
    if (!next || saving) return;
    setSaving(true);
    const saved = await onAdd(next, importance);
    setSaving(false);
    if (saved) {
      setContent("");
      setAdding(false);
    }
  };

  const confirmDelete = async () => {
    if (!pendingDelete || deleting) return;
    setDeleting(true);
    const deleted = await onDelete(pendingDelete.id);
    setDeleting(false);
    if (deleted) setPendingDelete(null);
  };

  return (
    <div className="space-y-3">
      <div className="flex flex-wrap gap-2">
        <button
          type="button"
          onClick={() => setAdding((current) => !current)}
          className="rounded-lg border border-border px-3 py-1.5 text-sm hover:bg-sidebar"
        >
          + 添加记忆
        </button>
        <button
          type="button"
          onClick={() => void onForget("importance_based")}
          className="rounded-lg border border-border px-3 py-1.5 text-sm hover:bg-sidebar"
        >
          按重要性遗忘
        </button>
        <button
          type="button"
          onClick={() => void onForget("time_based")}
          className="rounded-lg border border-border px-3 py-1.5 text-sm hover:bg-sidebar"
        >
          按时间遗忘
        </button>
        <button
          type="button"
          onClick={() => void onConsolidate()}
          className="rounded-lg border border-border px-3 py-1.5 text-sm hover:bg-sidebar"
        >
          整合相似记忆
        </button>
      </div>

      {adding && (
        <form
          className="grid gap-2 border-y border-border py-3 sm:grid-cols-[minmax(0,1fr)_150px_auto]"
          onSubmit={(event) => {
            event.preventDefault();
            void saveMemory();
          }}
        >
          <input
            value={content}
            onChange={(event) => setContent(event.target.value)}
            placeholder="要长期记住的内容"
            className="rounded-lg border border-border px-3 py-1.5 text-sm"
          />
          <label className="flex items-center gap-2 text-xs text-text-secondary">
            重要性
            <input
              type="range"
              min="0"
              max="1"
              step="0.1"
              value={importance}
              onChange={(event) => setImportance(Number(event.target.value))}
              className="min-w-0 flex-1"
            />
            {Math.round(importance * 100)}%
          </label>
          <button
            type="submit"
            disabled={saving || !content.trim()}
            className="rounded-lg bg-text px-3 py-1.5 text-sm text-white disabled:opacity-40"
          >
            {saving ? "保存中…" : "保存"}
          </button>
        </form>
      )}

      {filtered.length === 0 ? (
        <EmptyState
          title="还没有记忆"
          description="对 Agent 说“记住……”，或在这里添加。"
        />
      ) : (
        <div className="divide-y divide-border border-y border-border">
          {filtered.map((memory) => (
            <div key={memory.id} className="flex items-center gap-3 py-3">
              <div className="min-w-0 flex-1">
                <p data-no-i18n className="text-sm">
                  {memory.content}
                </p>
                <p className="mt-1 text-[11px] text-text-secondary">
                  重要性 {Math.round(memory.importance * 100)}%
                </p>
              </div>
              <button
                type="button"
                aria-label={`删除记忆：${memory.content}`}
                onClick={() => setPendingDelete(memory)}
                className="rounded-lg p-1.5 text-text-secondary hover:bg-sidebar hover:text-red-500"
              >
                <TrashIcon width={14} height={14} />
              </button>
            </div>
          ))}
        </div>
      )}

      <ConfirmActionDialog
        open={pendingDelete !== null}
        title="删除这条记忆？"
        description="此操作不可撤销。"
        confirmLabel={deleting ? "删除中…" : "删除"}
        busy={deleting}
        destructive
        onCancel={() => setPendingDelete(null)}
        onConfirm={() => void confirmDelete()}
      >
        {pendingDelete && (
          <p className="rounded-lg bg-sidebar px-3 py-2 text-sm">
            {pendingDelete.content}
          </p>
        )}
      </ConfirmActionDialog>
    </div>
  );
}
