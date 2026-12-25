"use client";

import Link from "next/link";
import { useEffect, useState } from "react";

import {
  listKnowledgeSources,
  listProjects,
  listTasks,
  reindexKnowledge,
  searchKnowledgeDetailed,
  type KnowledgeChunk,
  type KnowledgeRetrievalMode,
  type KnowledgeSource,
  type Project,
  type Task,
} from "@/lib/api";

type Scope = "all" | "project" | "task";

const SOURCE_LABELS: Record<string, string> = {
  project_file: "项目文件",
  task_attachment: "任务附件",
};

export default function KnowledgePage() {
  const [sources, setSources] = useState<KnowledgeSource[]>([]);
  const [totalSources, setTotalSources] = useState(0);
  const [totalChunks, setTotalChunks] = useState(0);
  const [projects, setProjects] = useState<Project[]>([]);
  const [tasks, setTasks] = useState<Task[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [reindexing, setReindexing] = useState(false);
  const [reindexMessage, setReindexMessage] = useState<string | null>(null);

  const [query, setQuery] = useState("");
  const [scope, setScope] = useState<Scope>("all");
  const [selectedProjectId, setSelectedProjectId] = useState("");
  const [selectedTaskId, setSelectedTaskId] = useState("");
  const [limit, setLimit] = useState(5);
  const [searching, setSearching] = useState(false);
  const [searchError, setSearchError] = useState<string | null>(null);
  const [results, setResults] = useState<KnowledgeChunk[] | null>(null);
  const [retrievalMode, setRetrievalMode] = useState<KnowledgeRetrievalMode | null>(null);

  useEffect(() => {
    let cancelled = false;
    Promise.all([listKnowledgeSources(), listProjects(), listTasks()])
      .then(([index, projectList, taskList]) => {
        if (cancelled) return;
        setSources(index.sources);
        setTotalSources(index.total_sources);
        setTotalChunks(index.total_chunks);
        setProjects(projectList);
        setTasks(taskList);
        setSelectedProjectId(projectList[0]?.id ?? "");
        setSelectedTaskId(taskList[0]?.id ?? "");
      })
      .catch(() => {
        if (!cancelled) setError("知识库加载失败，请检查 API 是否启动");
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, []);

  const handleReindex = async () => {
    if (reindexing) return;
    setReindexing(true);
    setReindexMessage(null);
    setError(null);
    try {
      const rebuilt = await reindexKnowledge();
      setSources(rebuilt.sources);
      setTotalSources(rebuilt.total_sources);
      setTotalChunks(rebuilt.total_chunks);
      setReindexMessage(`索引已重建：${rebuilt.total_sources} 个来源，${rebuilt.total_chunks} 个片段`);
    } catch {
      setError("重建索引失败，请稍后重试");
    } finally {
      setReindexing(false);
    }
  };

  const handleSearch = async (event: React.FormEvent) => {
    event.preventDefault();
    const q = query.trim();
    if (!q || searching) return;
    setSearching(true);
    setSearchError(null);
    try {
      const found = await searchKnowledgeDetailed(q, {
        projectId: scope === "project" ? selectedProjectId : undefined,
        taskId: scope === "task" ? selectedTaskId : undefined,
        limit,
      });
      setResults(found.chunks);
      setRetrievalMode(found.retrieval);
    } catch {
      setSearchError("检索失败，请稍后重试");
    } finally {
      setSearching(false);
    }
  };

  const projectName = (id: string | null) =>
    (id && projects.find((project) => project.id === id)?.name) || id || "未归属项目";
  const taskTitle = (id: string | null) =>
    (id && tasks.find((task) => task.id === id)?.title) || id || "未知任务";

  // 如果某类作用域当前没有可选项，则回退到全部范围，避免发出无效请求。
  const effectiveScope: Scope =
    scope === "project" && !selectedProjectId
      ? "all"
      : scope === "task" && !selectedTaskId
        ? "all"
        : scope;

  return (
    <section className="mx-auto flex h-full w-full max-w-6xl flex-col gap-4 overflow-y-auto p-6">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h1 className="text-xl font-semibold">知识库</h1>
          <p className="mt-1 text-sm text-text-secondary">
            查看本地索引来源、重建索引，并测试不同范围下的检索效果。
          </p>
        </div>
        <div className="flex items-center gap-2">
          <span className="text-xs text-text-secondary">
            {totalSources} 个来源 · {totalChunks} 个片段
          </span>
          <button
            type="button"
            onClick={() => void handleReindex()}
            disabled={reindexing}
            className="rounded-lg border border-border bg-surface px-3 py-1.5 text-xs font-medium hover:bg-sidebar disabled:opacity-40"
          >
            {reindexing ? "重建中…" : "重建索引"}
          </button>
        </div>
      </div>

      {error && (
        <div role="alert" className="rounded-lg border border-red-500/30 bg-red-500/5 px-3 py-2 text-sm text-red-500">
          {error}
        </div>
      )}
      {reindexMessage && (
        <div role="status" className="rounded-lg border border-border bg-surface px-3 py-2 text-sm text-text-secondary">
          {reindexMessage}
        </div>
      )}

      <div className="grid min-h-0 gap-4 lg:grid-cols-[minmax(0,1fr)_minmax(0,1.1fr)]">
        <section className="rounded-xl border border-border bg-surface p-4">
          <div className="mb-3 flex items-center justify-between gap-2">
            <div>
              <h2 className="text-base font-semibold">已索引来源</h2>
              <p className="text-xs text-text-secondary">项目文件与任务附件上传后自动进入本地索引。</p>
            </div>
            <Link href="/projects" className="text-xs text-text-secondary hover:text-text">
              管理项目文件
            </Link>
          </div>
          {loading ? (
            <p className="text-xs text-text-secondary">加载中…</p>
          ) : sources.length === 0 ? (
            <div className="rounded-lg border border-dashed border-border p-4 text-xs text-text-secondary">
              暂无已索引来源。先到
              <Link href="/projects" className="mx-1 underline hover:text-text">
                项目与文件
              </Link>
              上传文本文件，或在任务对话中添加附件。
            </div>
          ) : (
            <ul className="space-y-2">
              {sources.map((source) => (
                <li
                  key={`${source.source_type}:${source.source_id}`}
                  className="rounded-lg border border-border bg-background px-3 py-2"
                >
                  <div className="flex items-start justify-between gap-2">
                    <div className="min-w-0">
                      <p className="truncate text-sm font-medium">{source.name}</p>
                      <p className="mt-0.5 text-xs text-text-secondary">
                        {SOURCE_LABELS[source.source_type] ?? source.source_type} ·{" "}
                        {source.source_type === "project_file"
                          ? projectName(source.project_id)
                          : taskTitle(source.task_id)}{" "}
                        · {source.chunk_count} 个片段
                      </p>
                    </div>
                    {source.source_type === "project_file" ? (
                      <Link href="/projects" className="shrink-0 text-xs text-text-secondary hover:text-text">
                        查看
                      </Link>
                    ) : source.task_id ? (
                      <Link
                        href={`/t/${source.task_id}`}
                        className="shrink-0 text-xs text-text-secondary hover:text-text"
                      >
                        查看
                      </Link>
                    ) : null}
                  </div>
                </li>
              ))}
            </ul>
          )}
        </section>

        <section className="rounded-xl border border-border bg-surface p-4">
          <h2 className="text-base font-semibold">测试检索</h2>
          <form onSubmit={(event) => void handleSearch(event)} className="mt-3 space-y-3">
            <input
              aria-label="检索关键词"
              value={query}
              onChange={(event) => setQuery(event.target.value)}
              placeholder="输入关键词，例如：部署流程"
              className="w-full rounded-md border border-border bg-background px-3 py-2 text-sm"
            />
            <div className="flex flex-wrap items-center gap-2">
              <span className="text-xs text-text-secondary">检索范围</span>
              <div className="flex items-center gap-1 rounded-lg border border-border p-0.5">
                {([
                  ["all", "全部范围"],
                  ["project", "按项目"],
                  ["task", "按任务"],
                ] as const).map(([value, label]) => (
                  <button
                    key={value}
                    type="button"
                    aria-pressed={scope === value}
                    onClick={() => setScope(value)}
                    className={`rounded-md px-2.5 py-1 text-xs ${
                      scope === value ? "bg-text text-white" : "text-text-secondary hover:text-text"
                    }`}
                  >
                    {label}
                  </button>
                ))}
              </div>
            </div>
            {scope === "project" && (
              <select
                aria-label="选择检索项目"
                value={selectedProjectId}
                onChange={(event) => setSelectedProjectId(event.target.value)}
                className="w-full rounded-md border border-border bg-background px-3 py-2 text-sm"
              >
                {projects.length === 0 ? (
                  <option value="">暂无项目</option>
                ) : (
                  projects.map((project) => (
                    <option key={project.id} value={project.id}>
                      {project.name}
                    </option>
                  ))
                )}
              </select>
            )}
            {scope === "task" && (
              <select
                aria-label="选择检索任务"
                value={selectedTaskId}
                onChange={(event) => setSelectedTaskId(event.target.value)}
                className="w-full rounded-md border border-border bg-background px-3 py-2 text-sm"
              >
                {tasks.length === 0 ? (
                  <option value="">暂无任务</option>
                ) : (
                  tasks.map((task) => (
                    <option key={task.id} value={task.id}>
                      {task.title || task.id}
                    </option>
                  ))
                )}
              </select>
            )}
            <div className="flex items-center justify-between gap-2">
              <label className="flex items-center gap-2 text-xs text-text-secondary">
                返回结果数
                <select
                  aria-label="返回结果数"
                  value={limit}
                  onChange={(event) => setLimit(Number(event.target.value))}
                  className="rounded-md border border-border bg-background px-2 py-1 text-xs text-text"
                >
                  {[3, 5, 10, 20].map((value) => (
                    <option key={value} value={value}>
                      {value}
                    </option>
                  ))}
                </select>
              </label>
              <button
                type="submit"
                disabled={searching || !query.trim()}
                className="rounded-lg bg-text px-3 py-1.5 text-xs font-medium text-white disabled:opacity-40"
              >
                {searching ? "搜索中…" : "测试检索"}
              </button>
            </div>
          </form>

          {searchError && (
            <p role="alert" className="mt-3 text-xs text-red-500">
              {searchError}
            </p>
          )}

          <div className="mt-4">
            <div className="mb-2 flex items-center justify-between gap-2">
              <h3 className="text-sm font-medium">检索结果</h3>
              {results !== null && (
                <span className="text-xs text-text-secondary">
                  {retrievalMode === "hybrid" ? "混合检索（关键词 + 向量）" : "本地关键词检索"} · {results.length} 条
                </span>
              )}
            </div>
            {results === null ? (
              <p className="text-xs text-text-secondary">
                当前范围：{effectiveScope === "all" ? "全部范围" : effectiveScope === "project" ? `项目「${projectName(selectedProjectId)}」` : `任务「${taskTitle(selectedTaskId)}」`}
              </p>
            ) : results.length === 0 ? (
              <p className="text-xs text-text-secondary">没有检索到匹配的知识片段。</p>
            ) : (
              <ul className="space-y-2">
                {results.map((chunk) => (
                  <li key={chunk.id} className="rounded-lg border border-border bg-background p-3">
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <span className="text-sm font-medium">{chunk.name}</span>
                      <span className="text-xs text-text-secondary">
                        {SOURCE_LABELS[chunk.source_type] ?? chunk.source_type} · score {chunk.score.toFixed(2)}
                      </span>
                    </div>
                    <p className="mt-1 text-xs text-text-secondary">
                      {chunk.source_type === "project_file"
                        ? `项目：${projectName(chunk.project_id)}`
                        : `任务：${taskTitle(chunk.task_id)}`}
                    </p>
                    <p className="mt-2 whitespace-pre-wrap break-words text-sm">{chunk.content}</p>
                  </li>
                ))}
              </ul>
            )}
          </div>
        </section>
      </div>
    </section>
  );
}
