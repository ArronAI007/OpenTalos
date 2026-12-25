"use client";

import { useEffect, useRef, useState } from "react";

import {
  createProject,
  deleteProjectFile,
  getProjectFile,
  listProjectFiles,
  listProjects,
  uploadProjectFile,
  type Project,
  type ProjectFileMeta,
} from "@/lib/api";
import {
  ATTACHMENT_ACCEPT,
  formatFileSize,
  MAX_ATTACHMENTS,
  MAX_TOTAL_ATTACHMENT_BYTES,
  readAttachmentFile,
} from "@/lib/attachments";
import { saveExport } from "@/lib/exporters";
import { FileTextIcon, FolderIcon, TrashIcon, UploadIcon } from "@/components/ui/icons";

export default function ProjectsPage() {
  const [projects, setProjects] = useState<Project[]>([]);
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [files, setFiles] = useState<ProjectFileMeta[]>([]);
  const [loading, setLoading] = useState(true);
  const [filesLoading, setFilesLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [uploadError, setUploadError] = useState<string | null>(null);
  const [newProjectName, setNewProjectName] = useState("");
  const [creating, setCreating] = useState(false);
  const [uploading, setUploading] = useState(false);
  const [dragActive, setDragActive] = useState(false);
  const inputRef = useRef<HTMLInputElement>(null);

  useEffect(() => {
    let cancelled = false;
    listProjects()
      .then((items) => {
        if (cancelled) return;
        setProjects(items);
        setSelectedId(items[0]?.id ?? null);
        if (items.length === 0) setFilesLoading(false);
      })
      .catch(() => {
        if (cancelled) return;
        setError("项目加载失败，请检查 API 是否启动");
        setFilesLoading(false);
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, []);

  useEffect(() => {
    if (!selectedId) return;
    let cancelled = false;
    listProjectFiles(selectedId)
      .then((items) => {
        if (!cancelled) setFiles(items);
      })
      .catch(() => {
        if (!cancelled) setError("文件加载失败，请稍后重试");
      })
      .finally(() => {
        if (!cancelled) setFilesLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [selectedId]);

  const handleCreateProject = async (event: React.FormEvent) => {
    event.preventDefault();
    const name = newProjectName.trim();
    if (!name || creating) return;
    setCreating(true);
    setError(null);
    try {
      const project = await createProject(name);
      setProjects((prev) => [project, ...prev]);
      setFiles([]);
      setFilesLoading(true);
      setUploadError(null);
      setSelectedId(project.id);
      setNewProjectName("");
    } catch {
      setError("创建项目失败，请重试");
    } finally {
      setCreating(false);
    }
  };

  const handleFiles = async (incoming: FileList | File[]) => {
    if (!selectedId) return;
    const list = Array.from(incoming);
    if (list.length === 0) return;
    if (files.length + list.length > MAX_ATTACHMENTS) {
      setUploadError(`每个项目最多保留 ${MAX_ATTACHMENTS} 个近期文件`);
      return;
    }
    const total = files.reduce((sum, item) => sum + item.size, 0) + list.reduce((sum, item) => sum + item.size, 0);
    if (total > MAX_TOTAL_ATTACHMENT_BYTES) {
      setUploadError("文件总大小超过上限（约 1.5 MB）");
      return;
    }
    setUploading(true);
    setUploadError(null);
    try {
      const uploaded: ProjectFileMeta[] = [];
      for (const file of list) {
        const parsed = await readAttachmentFile(file);
        uploaded.push(
          await uploadProjectFile(selectedId, {
            name: parsed.name,
            type: parsed.type,
            content: parsed.content,
          }),
        );
      }
      setFiles((prev) => [...uploaded.reverse(), ...prev]);
    } catch (uploadFailure) {
      setUploadError(
        uploadFailure instanceof Error ? `上传文件失败：${uploadFailure.message}` : "上传文件失败",
      );
    } finally {
      setUploading(false);
    }
  };

  const handleDownload = async (file: ProjectFileMeta) => {
    if (!selectedId) return;
    try {
      const detail = await getProjectFile(selectedId, file.id);
      saveExport({ filename: detail.name, mime: detail.mime_type, data: detail.content });
    } catch {
      setError("下载失败，请重试");
    }
  };

  const handleDelete = async (file: ProjectFileMeta) => {
    if (!selectedId) return;
    try {
      await deleteProjectFile(selectedId, file.id);
      setFiles((prev) => prev.filter((item) => item.id !== file.id));
    } catch {
      setError("删除文件失败，请重试");
    }
  };

  const selectedProject = projects.find((project) => project.id === selectedId) ?? null;

  return (
    <section className="mx-auto flex h-full w-full max-w-6xl flex-col gap-4 overflow-y-auto p-6">
      <div>
        <h1 className="text-xl font-semibold">项目与文件</h1>
        <p className="mt-1 text-sm text-text-secondary">把项目资料集中保存，形成可下载、可复用的文本文件库。</p>
      </div>

      {error && (
        <div role="alert" className="rounded-lg border border-red-500/30 bg-red-500/5 px-3 py-2 text-sm text-red-500">
          {error}
        </div>
      )}

      <div className="grid min-h-0 flex-1 gap-4 md:grid-cols-[240px_minmax(0,1fr)]">
        <aside className="rounded-xl border border-border bg-surface p-3">
          <form onSubmit={(event) => void handleCreateProject(event)} className="mb-3 flex gap-1.5">
            <input
              aria-label="新项目名称"
              value={newProjectName}
              onChange={(event) => setNewProjectName(event.target.value)}
              placeholder="新项目名称"
              className="min-w-0 flex-1 rounded-md border border-border bg-background px-2 py-1.5 text-sm"
            />
            <button
              type="submit"
              disabled={creating || !newProjectName.trim()}
              className="rounded-md bg-text px-2.5 py-1.5 text-xs font-medium text-white disabled:opacity-40"
            >
              创建项目
            </button>
          </form>
          {loading ? (
            <p className="text-xs text-text-secondary">加载中…</p>
          ) : projects.length === 0 ? (
            <p className="text-xs text-text-secondary">暂无项目</p>
          ) : (
            <ul className="space-y-1">
              {projects.map((project) => (
                <li key={project.id}>
                  <button
                    type="button"
                    onClick={() => {
                      setSelectedId(project.id);
                      setFiles([]);
                      setFilesLoading(true);
                      setUploadError(null);
                    }}
                    aria-current={project.id === selectedId ? "true" : undefined}
                    className={`flex w-full items-center gap-2 rounded-lg px-2 py-1.5 text-left text-sm ${
                      project.id === selectedId
                        ? "bg-sidebar font-medium text-text"
                        : "text-text-secondary hover:bg-sidebar hover:text-text"
                    }`}
                  >
                    <FolderIcon width={15} height={15} />
                    <span className="truncate">{project.name}</span>
                  </button>
                </li>
              ))}
            </ul>
          )}
        </aside>

        <div className="rounded-xl border border-border bg-surface p-4">
          {!selectedProject ? (
            <p className="text-sm text-text-secondary">请选择或创建一个项目</p>
          ) : (
            <>
              <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
                <div>
                  <h2 className="text-base font-semibold">{selectedProject.name}</h2>
                  <p className="text-xs text-text-secondary">{files.length} 个文件</p>
                </div>
                <div className="flex items-center gap-2">
                  <input
                    ref={inputRef}
                    type="file"
                    multiple
                    accept={ATTACHMENT_ACCEPT}
                    aria-label="选择项目文件"
                    className="sr-only"
                    onChange={(event) => {
                      if (event.target.files) void handleFiles(event.target.files);
                      event.target.value = "";
                    }}
                  />
                  <button
                    type="button"
                    disabled={uploading}
                    onClick={() => inputRef.current?.click()}
                    className="flex items-center gap-1.5 rounded-lg border border-border px-2.5 py-1.5 text-xs hover:bg-sidebar disabled:opacity-40"
                  >
                    <UploadIcon width={14} height={14} />
                    {uploading ? "上传中…" : "上传文件"}
                  </button>
                </div>
              </div>

              <div
                onDragOver={(event) => {
                  event.preventDefault();
                  setDragActive(true);
                }}
                onDragLeave={() => setDragActive(false)}
                onDrop={(event) => {
                  event.preventDefault();
                  setDragActive(false);
                  if (event.dataTransfer.files.length > 0) void handleFiles(event.dataTransfer.files);
                }}
                className={`mb-3 rounded-xl border-2 border-dashed px-4 py-5 text-center text-xs transition-colors ${
                  dragActive ? "border-accent bg-accent/5 text-text" : "border-border text-text-secondary"
                }`}
              >
                拖放文件到这里，或点击上传（支持 txt / md / csv / json / 代码）
              </div>

              {uploadError && (
                <div role="alert" className="mb-3 rounded-lg border border-red-500/30 bg-red-500/5 px-3 py-2 text-xs text-red-500">
                  {uploadError}
                </div>
              )}

              {filesLoading ? (
                <p className="text-xs text-text-secondary">加载中…</p>
              ) : files.length === 0 ? (
                <p className="text-xs text-text-secondary">暂无文件</p>
              ) : (
                <ul className="divide-y divide-border rounded-lg border border-border">
                  {files.map((file) => (
                    <li key={file.id} className="flex items-center justify-between gap-3 px-3 py-2 text-sm">
                      <div className="flex min-w-0 items-center gap-2">
                        <FileTextIcon width={15} height={15} />
                        <span className="truncate" title={file.name}>{file.name}</span>
                        <span className="shrink-0 text-xs text-text-secondary">{formatFileSize(file.size)}</span>
                      </div>
                      <div className="flex shrink-0 items-center gap-1.5">
                        <button
                          type="button"
                          aria-label={`下载文件 ${file.name}`}
                          onClick={() => void handleDownload(file)}
                          className="rounded border border-border px-2 py-0.5 text-xs hover:bg-sidebar"
                        >
                          下载
                        </button>
                        <button
                          type="button"
                          aria-label={`删除文件 ${file.name}`}
                          onClick={() => void handleDelete(file)}
                          className="rounded p-1 text-text-secondary hover:bg-sidebar hover:text-red-500"
                        >
                          <TrashIcon width={14} height={14} />
                        </button>
                      </div>
                    </li>
                  ))}
                </ul>
              )}
            </>
          )}
        </div>
      </div>
    </section>
  );
}
