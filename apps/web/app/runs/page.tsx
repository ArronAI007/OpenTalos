"use client";

import { useEffect, useState } from "react";
import Link from "next/link";
import { deleteRun, listRuns, reportUrl, type RunSummary } from "@/lib/runs-api";
import { PageSkeleton } from "@/components/ui/PageSkeleton";
import { TrashIcon } from "@/components/ui/icons";
import {
  formatDuration,
  formatStartedAt,
  shortRunId,
  statusLabel,
} from "@/lib/run-format";

export default function RunsPage() {
  const [runs, setRuns] = useState<RunSummary[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [pendingDelete, setPendingDelete] = useState<RunSummary | null>(null);
  const [deleting, setDeleting] = useState(false);
  const [deleteError, setDeleteError] = useState<string | null>(null);

  useEffect(() => {
    listRuns()
      .then(setRuns)
      .catch((err) => setError(err instanceof Error ? err.message : "加载失败"));
  }, []);

  const handleDelete = async () => {
    if (pendingDelete === null) return;
    setDeleting(true);
    setDeleteError(null);
    try {
      await deleteRun(pendingDelete.session_id);
      setRuns((current) =>
        current?.filter((run) => run.session_id !== pendingDelete.session_id) ?? []
      );
      setPendingDelete(null);
    } catch (err) {
      setDeleteError(err instanceof Error ? err.message : "删除运行记录失败");
    } finally {
      setDeleting(false);
    }
  };

  if (error) {
    return (
      <section className="p-6">
        <h1 className="mb-4 text-xl font-semibold">运行记录</h1>
        <p className="text-sm text-red-500">{error}</p>
      </section>
    );
  }

  if (runs === null) return <PageSkeleton />;

  return (
    <section className="p-6">
      <h1 className="mb-4 text-xl font-semibold">运行记录</h1>
      <div className="mb-4 flex flex-wrap items-start justify-between gap-3">
        <p className="max-w-3xl text-sm text-text-secondary">
          运行记录展示 OpenTalos Agent 的执行 trace，用于排查步骤、工具调用和耗时；
          这里出现的 Token/成本是 trace 诊断值，不是 Provider 账单。模型调用与费用请以
          Gateway 账本为准。
        </p>
        <Link
          href="/usage"
          className="rounded-lg border border-border px-3 py-1.5 text-sm hover:bg-sidebar"
        >
          查看用量账本
        </Link>
      </div>

      <div className="rounded-xl border border-border bg-surface p-4">
        {runs.length === 0 ? (
          <p className="text-sm text-text-secondary">还没有运行记录。</p>
        ) : (
          <table className="w-full text-sm">
            <thead>
              <tr className="border-b border-border text-left text-text-secondary">
                <th className="py-2 pr-4 font-medium">状态</th>
                <th className="py-2 pr-4 font-medium">Agent</th>
                <th className="py-2 pr-4 font-medium">任务</th>
                <th className="py-2 pr-4 font-medium">开始时间</th>
                <th className="py-2 pr-4 font-medium">耗时</th>
                <th className="py-2 pr-4 font-medium">Token</th>
                <th className="py-2 pr-4 font-medium">报告</th>
                <th className="py-2 font-medium">删除</th>
              </tr>
            </thead>
            <tbody>
              {runs.map((run) => (
                <tr key={run.session_id} className="border-b border-border last:border-0">
                  <td className="py-2 pr-4">
                    <span className={run.status === "failed" ? "text-red-500" : ""}>
                      {statusLabel(run.status)}
                    </span>
                  </td>
                  <td className="py-2 pr-4">{run.agent_name ?? "—"}</td>
                  <td className="py-2 pr-4">
                    <div>
                      {run.task_id ? (
                        run.task_title ? (
                          <Link href={`/t/${run.task_id}`} className="hover:underline">
                            {run.task_title}
                          </Link>
                        ) : (
                          <span className="text-text-secondary">（任务已删除）</span>
                        )
                      ) : (
                        <span className="text-text-secondary">（无关联任务）</span>
                      )}
                    </div>
                    <div className="mt-0.5 font-mono text-[11px] text-text-secondary">
                      {shortRunId(run.session_id)}
                    </div>
                  </td>
                  <td className="py-2 pr-4 font-mono text-xs">
                    {formatStartedAt(run.started_at)}
                  </td>
                  <td className="py-2 pr-4">{formatDuration(run)}</td>
                  <td className="py-2 pr-4">
                    {run.total_tokens}
                    {run.total_cost > 0 && (
                      <span className="ml-1 text-xs text-text-secondary">
                        (${run.total_cost.toFixed(4)})
                      </span>
                    )}
                  </td>
                  <td className="py-2 pr-4">
                    <a
                      href={reportUrl(run.session_id)}
                      target="_blank"
                      rel="noopener noreferrer"
                      className="text-accent hover:underline"
                    >
                      查看报告 →
                    </a>
                  </td>
                  <td className="py-2">
                    <button
                      type="button"
                      onClick={() => {
                        setDeleteError(null);
                        setPendingDelete(run);
                      }}
                      aria-label={`删除运行记录 ${shortRunId(run.session_id)}`}
                      title="删除运行记录"
                      className="rounded-md p-1.5 text-text-secondary hover:bg-sidebar hover:text-red-500"
                    >
                      <TrashIcon width={15} height={15} />
                    </button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </div>
      <ConfirmDeleteRunDialog
        run={pendingDelete}
        busy={deleting}
        error={deleteError}
        onCancel={() => {
          if (!deleting) {
            setPendingDelete(null);
            setDeleteError(null);
          }
        }}
        onConfirm={() => void handleDelete()}
      />
    </section>
  );
}

function ConfirmDeleteRunDialog({
  run,
  busy,
  error,
  onCancel,
  onConfirm,
}: {
  run: RunSummary | null;
  busy: boolean;
  error: string | null;
  onCancel: () => void;
  onConfirm: () => void;
}) {
  useEffect(() => {
    if (run === null) return;
    const onKey = (event: KeyboardEvent) => {
      if (event.key === "Escape" && !busy) onCancel();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [busy, onCancel, run]);

  if (run === null) return null;

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center px-4">
      <div className="absolute inset-0 bg-black/50" onClick={onCancel} aria-hidden="true" />
      <div
        role="alertdialog"
        aria-modal="true"
        className="relative z-10 w-full max-w-sm rounded-xl bg-surface p-5 shadow-2xl"
      >
        <h2 className="text-sm font-semibold">
          删除运行记录 {shortRunId(run.session_id)}？
        </h2>
        <p className="mt-1.5 text-sm text-text-secondary">
          对应轨迹和 HTML 报告会一起删除，此操作不可撤销。
        </p>
        {error && <p className="mt-3 text-xs text-red-500">{error}</p>}
        <div className="mt-4 flex justify-end gap-2">
          <button
            type="button"
            autoFocus
            disabled={busy}
            onClick={onCancel}
            className="rounded-lg border border-border px-3 py-1.5 text-sm hover:bg-sidebar disabled:opacity-50"
          >
            取消
          </button>
          <button
            type="button"
            disabled={busy}
            onClick={onConfirm}
            className="rounded-lg bg-red-500 px-3 py-1.5 text-sm text-white hover:bg-red-600 disabled:opacity-50"
          >
            {busy ? "删除中…" : "删除"}
          </button>
        </div>
      </div>
    </div>
  );
}
