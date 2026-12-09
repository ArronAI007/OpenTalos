"use client";

import Link from "next/link";
import { useEffect, useMemo, useState } from "react";
import { useRouter } from "next/navigation";

import {
  createAgentDraft,
  createTask,
  deleteCustomAgent,
  listCustomAgents,
  previewAgent,
  updateCustomAgent,
  type AgentDraft,
  type CustomAgent,
} from "@/lib/api";
import { TrashIcon } from "@/components/ui/icons";
import { PageSkeleton } from "@/components/ui/PageSkeleton";
import { AgentPlatformPanel } from "@/components/agents/AgentPlatformPanel";
import { AgentQuickStart } from "@/components/agents/AgentQuickStart";

const TEMPLATES = [
  { label: "周报整理", prompt: "帮我把零散笔记整理成结构清晰的周报" },
  { label: "代码审查", prompt: "做一个严谨的代码审查员，只指出真正的问题" },
  { label: "英语陪练", prompt: "一个耐心的英语口语陪练" },
  { label: "数据总结", prompt: "把表格数据总结成要点，并指出异常值" },
  { label: "翻译润色", prompt: "把中文翻译成自然的英文，并保留原意" },
];

const RESOURCE_LINKS = [
  {
    label: "指令",
    href: "/resources?tab=instructions",
    description: "可分配给 Agent 的指令集合",
  },
  {
    label: "记忆",
    href: "/resources?tab=memory",
    description: "跨会话共享的长期记忆",
  },
  { label: "MCP 服务器", href: "/mcp", description: "外部工具与数据源" },
  { label: "技能", href: "/skills", description: "可复用的技能与脚本" },
  {
    label: "Hooks",
    href: "/resources?tab=hooks",
    description: "Agent 运行时钩子",
  },
  {
    label: "环境变量",
    href: "/resources?tab=environment",
    description: "可应用的 Agent 环境变量",
  },
  {
    label: "跨 Agent Library",
    href: "/resources?tab=agents",
    description: "共享给多个 Agent 的资源",
  },
];

type TabId = "mine" | "local" | "resources";

export default function AgentsPage() {
  const router = useRouter();
  const [tab, setTab] = useState<TabId>("mine");
  const [agents, setAgents] = useState<CustomAgent[] | null>(null);
  const [prompt, setPrompt] = useState("");
  const [generating, setGenerating] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [busyId, setBusyId] = useState<string | null>(null);
  const [focusAgentId, setFocusAgentId] = useState<string | null>(null);
  const [query, setQuery] = useState("");
  const [sortBy, setSortBy] = useState<"recent" | "name">("recent");
  const [draft, setDraft] = useState<AgentDraft | null>(null);
  const [editingId, setEditingId] = useState<string | null>(null);
  const [skillsText, setSkillsText] = useState("");

  useEffect(() => {
    const focus = new URLSearchParams(window.location.search).get("focus");
    if (focus) {
      // eslint-disable-next-line react-hooks/set-state-in-effect
      setFocusAgentId(focus);
      setTab("local");
    }
  }, []);

  useEffect(() => {
    listCustomAgents()
      .then(setAgents)
      .catch(() => {
        setAgents([]);
        setError("无法加载 Agent 列表，请检查 API 是否启动");
      });
  }, []);

  const openDraft = (next: AgentDraft, id: string | null) => {
    setDraft(next);
    setEditingId(id);
    setSkillsText(next.skills.join(", "));
    setError(null);
  };

  const handlePreview = async () => {
    const text = prompt.trim();
    if (!text || generating) return;
    setGenerating(true);
    setError(null);
    try {
      openDraft(await previewAgent(text), null);
    } catch (err) {
      setError(err instanceof Error ? err.message : "生成失败");
    } finally {
      setGenerating(false);
    }
  };

  const handleSaveDraft = async () => {
    if (!draft) return;
    const payload: AgentDraft = {
      ...draft,
      skills: skillsText.split(",").map((item) => item.trim()).filter(Boolean),
    };
    try {
      if (editingId) {
        const updated = await updateCustomAgent(editingId, payload);
        setAgents((prev) => prev?.map((agent) => (agent.id === editingId ? updated : agent)) ?? [updated]);
      } else {
        const created = await createAgentDraft(payload);
        setAgents((prev) => [created, ...(prev ?? [])]);
        setPrompt("");
      }
      setDraft(null);
      setEditingId(null);
      setError(null);
    } catch (err) {
      setError(err instanceof Error ? err.message : "保存失败");
    }
  };

  const handleRegenerate = async (agent: CustomAgent) => {
    if (!agent.source_prompt) return;
    setGenerating(true);
    setError(null);
    try {
      openDraft(await previewAgent(agent.source_prompt), null);
    } catch (err) {
      setError(err instanceof Error ? err.message : "生成失败");
    } finally {
      setGenerating(false);
    }
  };

  const handleUse = async (id: string) => {
    setBusyId(id);
    setError(null);
    try {
      const task = await createTask(id);
      router.push(`/t/${task.id}`);
    } catch {
      setError("创建任务失败，请检查 API 是否启动");
      setBusyId(null);
    }
  };

  const handleDelete = async (agent: CustomAgent) => {
    if (!window.confirm(`删除 Agent「${agent.name}」？此操作不可恢复。`)) return;
    setBusyId(agent.id);
    setError(null);
    try {
      await deleteCustomAgent(agent.id);
      setAgents((prev) => prev?.filter((item) => item.id !== agent.id) ?? null);
    } catch {
      setError("删除失败，请检查 API 是否启动");
    } finally {
      setBusyId(null);
    }
  };

  const visibleAgents = useMemo(() => {
    const items = (agents ?? []).filter(
      (agent) => !query || `${agent.name} ${agent.description}`.toLowerCase().includes(query.toLowerCase())
    );
    return [...items].sort((left, right) =>
      sortBy === "name" ? left.name.localeCompare(right.name) : right.created_at.localeCompare(left.created_at)
    );
  }, [agents, query, sortBy]);

  if (agents === null) return <PageSkeleton />;

  return (
    <section className="p-6">
      <div className="mb-4 flex flex-wrap items-center gap-2">
        <div className="flex rounded-lg border border-border bg-surface p-1">
          {([
            ["mine", "我的 Agent"],
            ["local", "本机 Agent"],
            ["resources", "配置与资源"],
          ] as const).map(([id, label]) => (
            <button
              key={id}
              type="button"
              onClick={() => setTab(id)}
              aria-current={tab === id ? "page" : undefined}
              className={`rounded-md px-3 py-1.5 text-sm ${tab === id ? "bg-sidebar font-medium text-text" : "text-text-secondary hover:bg-sidebar hover:text-text"}`}
            >
              {label}
            </button>
          ))}
        </div>
        <span className="flex-1" />
        {tab === "mine" && (
          <div className="flex items-center gap-2">
            <input
              value={query}
              onChange={(event) => setQuery(event.target.value)}
              placeholder="搜索我的 Agent"
              className="h-8 rounded-lg border border-border bg-surface px-2 text-xs"
            />
            <select
              value={sortBy}
              onChange={(event) => setSortBy(event.target.value as "recent" | "name")}
              className="h-8 rounded-lg border border-border bg-surface px-2 text-xs"
              aria-label="排序"
            >
              <option value="recent">最近创建</option>
              <option value="name">按名称</option>
            </select>
          </div>
        )}
      </div>

      {error && <p className="mb-3 text-sm text-red-500">{error}</p>}

      {tab === "mine" && (
        <div>
          <AgentQuickStart
            onSelectAgent={(agentId) => {
              setTab("local");
              setFocusAgentId(agentId);
            }}
          />

          <div className="mb-6 rounded-xl border border-border bg-surface p-4">
            <h2 className="mb-2 text-sm font-medium">创建自建 Agent</h2>
            <div className="mb-2 flex flex-wrap gap-1.5">
              {TEMPLATES.map((template) => (
                <button
                  key={template.label}
                  type="button"
                  onClick={() => setPrompt(template.prompt)}
                  className="rounded-full border border-border px-2.5 py-1 text-xs text-text-secondary hover:bg-sidebar"
                >
                  {template.label}
                </button>
              ))}
            </div>
            <textarea
              value={prompt}
              onChange={(event) => setPrompt(event.target.value)}
              onKeyDown={(event) => {
                if (event.key === "Enter" && (event.metaKey || event.ctrlKey) && !event.nativeEvent.isComposing) {
                  event.preventDefault();
                  void handlePreview();
                }
              }}
              maxLength={500}
              rows={2}
              placeholder="描述你想要的 Agent，生成后可预览并编辑"
              className="w-full resize-none rounded-lg border border-border bg-transparent p-2 text-sm outline-none focus:border-text-secondary"
            />
            <div className="mt-2 flex flex-wrap items-center gap-2">
              <span className="text-[11px] text-text-secondary">示例：</span>
              {TEMPLATES.slice(0, 3).map((template) => (
                <button
                  key={template.label}
                  type="button"
                  onClick={() => setPrompt(template.prompt)}
                  className="text-[11px] text-text-secondary underline-offset-2 hover:underline"
                >
                  {template.prompt}
                </button>
              ))}
              <button
                type="button"
                onClick={() => void handlePreview()}
                disabled={generating || !prompt.trim()}
                className="ml-auto rounded-lg bg-black px-3 py-1.5 text-sm text-white disabled:opacity-40"
              >
                {generating ? "生成中…" : "生成预览"}
              </button>
            </div>
          </div>

          {visibleAgents.length === 0 ? (
            <div className="rounded-lg border border-dashed border-border px-5 py-8 text-center text-sm text-text-secondary">
              {query ? "没有匹配的 Agent，试试清除搜索。" : "还没有自建的 Agent。任务默认由通用的 ReAct Agent 执行。"}
            </div>
          ) : (
            <ul className="grid gap-3 sm:grid-cols-2">
              {visibleAgents.map((agent) => (
                <li key={agent.id} className="flex flex-col rounded-lg border border-border bg-surface p-4">
                  <div className="flex items-start justify-between gap-2">
                    <div className="min-w-0">
                      <p data-no-i18n className="truncate text-sm font-medium">{agent.name}</p>
                      <p className="mt-0.5 text-[11px] text-text-secondary">
                        默认模型
                        {agent.skills.length > 0 ? ` · ${agent.skills.length} 个技能` : " · 无技能限定"}
                        {agent.created_at ? ` · ${agent.created_at.slice(0, 10)}` : ""}
                      </p>
                    </div>
                    <div className="flex shrink-0 gap-1">
                      <button
                        type="button"
                        onClick={() => openDraft({
                          name: agent.name,
                          description: agent.description,
                          system_prompt: agent.system_prompt,
                          skills: agent.skills,
                          source_prompt: agent.source_prompt,
                        }, agent.id)}
                        className="rounded border border-border px-2 py-0.5 text-[11px] hover:bg-sidebar"
                      >
                        编辑
                      </button>
                      <button
                        type="button"
                        onClick={() => openDraft({
                          name: `${agent.name} 副本`,
                          description: agent.description,
                          system_prompt: agent.system_prompt,
                          skills: agent.skills,
                          source_prompt: agent.source_prompt,
                        }, null)}
                        className="rounded border border-border px-2 py-0.5 text-[11px] hover:bg-sidebar"
                      >
                        复制
                      </button>
                      {agent.source_prompt && (
                        <button
                          type="button"
                          disabled={generating}
                          onClick={() => void handleRegenerate(agent)}
                          className="rounded border border-border px-2 py-0.5 text-[11px] hover:bg-sidebar disabled:opacity-40"
                        >
                          重新生成
                        </button>
                      )}
                      <button
                        type="button"
                        aria-label={`删除 ${agent.name}`}
                        disabled={busyId === agent.id}
                        onClick={() => void handleDelete(agent)}
                        className="rounded border border-border px-2 py-0.5 text-[11px] text-text-secondary hover:border-red-300 hover:text-red-500 disabled:opacity-40"
                      >
                        <TrashIcon />
                      </button>
                    </div>
                  </div>
                  <p data-no-i18n className="mt-2 line-clamp-2 text-sm text-text-secondary">{agent.description}</p>
                  <details className="mt-2 text-xs text-text-secondary">
                    <summary className="cursor-pointer">角色设定</summary>
                    <p data-no-i18n className="mt-1 whitespace-pre-wrap">{agent.system_prompt}</p>
                  </details>
                  {agent.skills.length > 0 && (
                    <p className="mt-2 text-xs text-text-secondary">技能：{agent.skills.join("、")}</p>
                  )}
                  <div className="mt-auto flex flex-wrap gap-2 pt-3">
                    <button
                      type="button"
                      disabled={busyId === agent.id}
                      onClick={() => void handleUse(agent.id)}
                      className="rounded-lg bg-accent px-3 py-1.5 text-sm font-medium text-white disabled:opacity-40"
                    >
                      用它开始新任务
                    </button>
                    <Link
                      href="/resources"
                      className="rounded-lg border border-border px-3 py-1.5 text-sm hover:bg-sidebar"
                    >
                      资源
                    </Link>
                  </div>
                </li>
              ))}
            </ul>
          )}
        </div>
      )}

      {tab === "local" && (
        <AgentPlatformPanel
          focusAgentId={focusAgentId}
          onFocusHandled={() => setFocusAgentId(null)}
        />
      )}

      {tab === "resources" && (
        <div className="grid gap-2 sm:grid-cols-2 xl:grid-cols-3">
          {RESOURCE_LINKS.map((item) => (
            <Link
              key={item.label}
              href={item.href}
              className="rounded-lg border border-border bg-surface p-4 hover:border-text-secondary"
            >
              <p className="text-sm font-medium">{item.label}</p>
              <p className="mt-1 text-xs text-text-secondary">{item.description}</p>
            </Link>
          ))}
        </div>
      )}

      {draft && (
        <div className="fixed inset-0 z-50 flex items-start justify-center overflow-y-auto bg-black/40 p-4">
          <div role="dialog" aria-modal="true" aria-label="编辑 Agent" className="mt-10 w-full max-w-2xl rounded-xl border border-border bg-surface p-5">
            <h2 className="text-base font-semibold">{editingId ? "编辑 Agent" : "预览并保存 Agent"}</h2>
            <div className="mt-3 space-y-3 text-sm">
              <label className="block">
                <span className="text-xs text-text-secondary">名称</span>
                <input
                  value={draft.name}
                  onChange={(event) => setDraft({ ...draft, name: event.target.value })}
                  className="mt-1 w-full rounded-lg border border-border bg-surface px-2 py-1.5"
                />
              </label>
              <label className="block">
                <span className="text-xs text-text-secondary">描述</span>
                <input
                  value={draft.description}
                  onChange={(event) => setDraft({ ...draft, description: event.target.value })}
                  className="mt-1 w-full rounded-lg border border-border bg-surface px-2 py-1.5"
                />
              </label>
              <label className="block">
                <span className="text-xs text-text-secondary">角色设定</span>
                <textarea
                  value={draft.system_prompt}
                  onChange={(event) => setDraft({ ...draft, system_prompt: event.target.value })}
                  rows={6}
                  className="mt-1 w-full rounded-lg border border-border bg-surface px-2 py-1.5"
                />
              </label>
              <label className="block">
                <span className="text-xs text-text-secondary">技能（逗号分隔）</span>
                <input
                  value={skillsText}
                  onChange={(event) => setSkillsText(event.target.value)}
                  className="mt-1 w-full rounded-lg border border-border bg-surface px-2 py-1.5"
                />
              </label>
            </div>
            <div className="mt-4 flex justify-end gap-2">
              <button
                type="button"
                onClick={() => {
                  setDraft(null);
                  setEditingId(null);
                }}
                className="rounded-lg border border-border px-3 py-1.5 text-sm hover:bg-sidebar"
              >
                取消
              </button>
              <button
                type="button"
                onClick={() => void handleSaveDraft()}
                className="rounded-lg bg-accent px-3 py-1.5 text-sm font-medium text-white"
              >
                {editingId ? "保存修改" : "保存 Agent"}
              </button>
            </div>
          </div>
        </div>
      )}
    </section>
  );
}
