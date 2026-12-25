"use client";

import { useMemo, useState } from "react";
import ReactMarkdown from "react-markdown";
import remarkGfm from "remark-gfm";

import type { UiMessage } from "@/lib/chat-events";
import { extractArtifacts } from "@/lib/artifacts";
import { artifactExport, saveExport, type ExportFormat } from "@/lib/exporters";
import { copyText } from "@/lib/clipboard";

export function TaskArtifactsPanel({
  messages,
  onClose,
}: {
  messages: UiMessage[];
  onClose?: () => void;
}) {
  const artifacts = useMemo(() => extractArtifacts(messages), [messages]);
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const selected =
    artifacts.find((item) => item.id === selectedId) ?? artifacts[0] ?? null;
  const [copied, setCopied] = useState(false);

  const handleExport = (format: ExportFormat) => {
    if (!selected) return;
    saveExport(artifactExport(selected, format));
  };

  const handleCopy = async () => {
    if (!selected) return;
    const ok = await copyText(selected.content);
    setCopied(ok);
    setTimeout(() => setCopied(false), 1500);
  };

  return (
    <aside
      aria-label="产物"
      data-testid="artifacts-panel"
      className="flex h-full w-full max-w-sm shrink-0 flex-col border-l border-border bg-surface lg:w-80"
    >
      <div className="flex items-center justify-between border-b border-border px-3 py-2">
        <div className="flex items-center gap-2">
          <h2 className="text-sm font-semibold">产物</h2>
          {artifacts.length > 0 && (
            <span className="rounded-full bg-sidebar px-1.5 py-0.5 text-[11px] text-text-secondary">
              {artifacts.length}
            </span>
          )}
        </div>
        {onClose && (
          <button
            type="button"
            aria-label="关闭产物面板"
            onClick={onClose}
            className="rounded p-1 text-text-secondary hover:bg-sidebar hover:text-text"
          >
            ×
          </button>
        )}
      </div>

      {!selected ? (
        <div className="flex flex-1 items-center justify-center px-4 text-center text-xs text-text-secondary">
          回复中的 Markdown 或代码块会出现在这里
        </div>
      ) : (
        <div className="flex min-h-0 flex-1 flex-col">
          <div className="flex max-h-28 flex-wrap gap-1 overflow-y-auto border-b border-border p-2">
            {artifacts.map((artifact) => (
              <button
                key={artifact.id}
                type="button"
                onClick={() => setSelectedId(artifact.id)}
                className={`max-w-full truncate rounded-md px-2 py-1 text-xs ${
                  artifact.id === selected.id
                    ? "bg-sidebar font-medium text-text"
                    : "text-text-secondary hover:bg-sidebar"
                }`}
                title={artifact.title}
              >
                {artifact.kind === "markdown" ? "MD" : artifact.kind.toUpperCase()} · {artifact.title}
              </button>
            ))}
          </div>

          <div className="min-h-0 flex-1 overflow-y-auto p-3">
            <div className="mb-2 flex flex-wrap items-center gap-1.5">
              <button
                type="button"
                onClick={() => handleExport("md")}
                className="rounded-md border border-border px-2 py-1 text-xs hover:bg-sidebar"
              >
                Markdown
              </button>
              {selected.kind === "csv" && (
                <button
                  type="button"
                  onClick={() => handleExport("csv")}
                  className="rounded-md border border-border px-2 py-1 text-xs hover:bg-sidebar"
                >
                  CSV
                </button>
              )}
              <button
                type="button"
                onClick={() => handleExport("docx")}
                className="rounded-md border border-border px-2 py-1 text-xs hover:bg-sidebar"
              >
                Word
              </button>
              <button
                type="button"
                onClick={() => void handleCopy()}
                className="rounded-md border border-border px-2 py-1 text-xs hover:bg-sidebar"
              >
                {copied ? "已复制" : "复制"}
              </button>
            </div>

            {selected.kind === "markdown" ? (
              <div className="md text-sm">
                <ReactMarkdown remarkPlugins={[remarkGfm]}>{selected.content}</ReactMarkdown>
              </div>
            ) : (
              <pre className="overflow-x-auto whitespace-pre-wrap rounded-lg border border-border bg-sidebar p-3 text-xs">
                {selected.content}
              </pre>
            )}
          </div>
        </div>
      )}
    </aside>
  );
}
