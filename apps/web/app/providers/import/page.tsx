"use client";

import { useState } from "react";

import { ManagementPageHeader } from "@/components/ui/ManagementPage";
import {
  applyProviderImport,
  previewProviderImport,
  type ImportedProvider,
} from "@/lib/provider-import-api";

const SOURCES = [
  { id: "ccswitch", label: "CC Switch" },
  { id: "claude", label: "Claude Code" },
  { id: "codex", label: "Codex" },
  { id: "alma", label: "Alma" },
];

export default function ProviderImportPage() {
  const [source, setSource] = useState("ccswitch");
  const [content, setContent] = useState("");
  const [preview, setPreview] = useState<ImportedProvider[]>([]);
  const [message, setMessage] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const previewNow = async () => {
    setError(null);
    setMessage(null);
    try {
      const result = await previewProviderImport(source, content);
      setPreview(result.providers);
      setMessage(`识别到 ${result.count} 个 Provider`);
    } catch (err) {
      setError(err instanceof Error ? err.message : "预览失败");
    }
  };

  const applyNow = async () => {
    setError(null);
    setMessage(null);
    try {
      const result = await applyProviderImport(source, content);
      setMessage(`已导入 ${result.created.length} 个，跳过 ${result.skipped.length} 个`);
    } catch (err) {
      setError(err instanceof Error ? err.message : "导入失败");
    }
  };

  return (
    <section className="p-6">
      <ManagementPageHeader title="Provider 导入" description="从 CC Switch、Claude Code、Codex 或 Alma 配置中导入 Provider。" />
      <div className="grid gap-4 lg:grid-cols-2">
        <div className="rounded-lg border border-border bg-surface p-4">
          <label className="text-sm">来源
            <select value={source} onChange={(event) => setSource(event.target.value)} className="mt-1 w-full rounded-lg border border-border px-3 py-2">
              {SOURCES.map((item) => <option key={item.id} value={item.id}>{item.label}</option>)}
            </select>
          </label>
          <textarea value={content} onChange={(event) => setContent(event.target.value)} rows={16} placeholder="粘贴 JSON / TOML 配置内容" className="mt-3 w-full rounded-lg border border-border bg-transparent p-3 font-mono text-xs" />
          <div className="mt-3 flex gap-2">
            <button type="button" onClick={() => void previewNow()} className="rounded-lg border border-border px-3 py-1.5 text-sm">预览</button>
            <button type="button" onClick={() => void applyNow()} disabled={!preview.length} className="rounded-lg bg-accent px-3 py-1.5 text-sm text-white disabled:opacity-50">导入</button>
          </div>
          {message && <p className="mt-3 text-sm text-emerald-600">{message}</p>}
          {error && <p className="mt-3 text-sm text-red-500">{error}</p>}
        </div>
        <div className="rounded-lg border border-border bg-surface p-4">
          <h2 className="text-sm font-medium">预览</h2>
          <div className="mt-3 divide-y divide-border">
            {preview.map((item) => (
              <div key={`${item.provider}-${item.name}`} className="py-2 text-sm">
                <p className="font-medium">{item.name}</p>
                <p className="font-mono text-xs text-text-secondary">{item.provider} · {item.base_url}</p>
                <p className="font-mono text-xs text-text-secondary">{item.api_key || "无 API Key"}</p>
              </div>
            ))}
            {preview.length === 0 && <p className="py-8 text-sm text-text-secondary">粘贴配置后点击预览。</p>}
          </div>
        </div>
      </div>
    </section>
  );
}
