"use client";

import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import {
  Suspense,
  useCallback,
  useEffect,
  useMemo,
  useRef,
  useState,
} from "react";

import {
  addMySkill,
  getSkillDetail,
  listCustomAgents,
  listSkills,
  removeMySkill,
  type CustomAgent,
  type SkillsResponse,
} from "@/lib/api";
import {
  applyAgentLibraryItem,
  applyAgentLibraryItemToAgents,
  createAgentLibraryItem,
  deleteAgentLibraryItem,
  exportAgentBackups,
  importAgentBackups,
  listAgentBackups,
  listAgentCatalog,
  listAgentLibrary,
  listAgentResources,
  moveAgentLibraryItem,
  removeAgentLibraryItem,
  restoreAgentBackup,
  syncAgentLibrary,
  updateAgentLibraryItem,
  type AgentBackup,
  type AgentLibraryItem,
  type AgentLibraryKind,
  type AgentPlatformAgent,
  type AgentResourceIndex,
} from "@/lib/agent-platform-api";
import {
  listMCPServers,
  setMCPServerEnabled,
  type MCPServer,
} from "@/lib/mcp-api";
import {
  consolidateMemories,
  createMemory,
  deleteMemory,
  forgetMemories,
  listMemories,
  type Memory,
} from "@/lib/memory-api";
import { listPlugins, type PluginRecord } from "@/lib/m7-api";
import { ManagementPageHeader } from "@/components/ui/ManagementPage";
import { ExternalLinkIcon, SearchIcon } from "@/components/ui/icons";
import { PageSkeleton } from "@/components/ui/PageSkeleton";
import { AgentsPanel } from "@/components/resources/AgentsPanel";
import { BackupsPanel } from "@/components/resources/BackupsPanel";
import { LibraryResourcePanel } from "@/components/resources/LibraryResourcePanel";
import { MCPPanel } from "@/components/resources/MCPPanel";
import { MemoryPanel } from "@/components/resources/MemoryPanel";
import { PluginsPanel } from "@/components/resources/PluginsPanel";
import {
  RESOURCE_NAV_GROUPS,
  RESOURCE_NAV_ITEMS,
  ResourceNavigation,
  SECTION_SCOPES,
} from "@/components/resources/ResourceNavigation";
import { ResourceSourceBoundary } from "@/components/resources/ResourceSourceBoundary";
import { SkillsPanel } from "@/components/resources/SkillsPanel";
import {
  INITIAL_SOURCE_STATES,
  LIBRARY_SECTIONS,
  RESOURCE_SOURCE_IDS,
  type ResourceSourceId,
} from "@/components/resources/resource-types";
import {
  parseResourceSection,
  resourceSectionHref,
  type ResourceSectionId,
} from "@/lib/resource-sections";

export default function ResourcesPage() {
  return (
    <Suspense fallback={<PageSkeleton />}>
      <ResourcesPageContent />
    </Suspense>
  );
}

function ResourcesPageContent() {
  const router = useRouter();
  const searchParams = useSearchParams();
  const section = parseResourceSection(searchParams.get("tab"));
  const [showEmptySections, setShowEmptySections] = useState(false);
  const [query, setQuery] = useState("");
  const [skills, setSkills] = useState<SkillsResponse | null>(null);
  const [mcpServers, setMcpServers] = useState<MCPServer[]>([]);
  const [customAgents, setCustomAgents] = useState<CustomAgent[]>([]);
  const [externalAgents, setExternalAgents] = useState<AgentPlatformAgent[]>([]);
  const [resourceIndex, setResourceIndex] = useState<AgentResourceIndex | null>(
    null
  );
  const [library, setLibrary] = useState<AgentLibraryItem[]>([]);
  const [memories, setMemories] = useState<Memory[]>([]);
  const [plugins, setPlugins] = useState<PluginRecord[]>([]);
  const [backups, setBackups] = useState<AgentBackup[] | null>(null);
  const [backupsOpen, setBackupsOpen] = useState(false);
  const [backupBusy, setBackupBusy] = useState(false);
  const [syncBusy, setSyncBusy] = useState(false);
  const [syncResult, setSyncResult] = useState<{
    synced: number;
    errors: Array<{ item_id: string; agent_id: string; error: string }>;
  } | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [sourceStates, setSourceStates] = useState(INITIAL_SOURCE_STATES);
  const sourceRequests = useRef(
    Object.fromEntries(
      RESOURCE_SOURCE_IDS.map((id) => [id, 0])
    ) as Record<ResourceSourceId, number>
  );

  const loadSource = useCallback(async (source: ResourceSourceId) => {
    const request = sourceRequests.current[source] + 1;
    sourceRequests.current[source] = request;
    setSourceStates((current) => ({
      ...current,
      [source]: { status: "loading", error: null },
    }));

    try {
      if (source === "skills") setSkills(await listSkills());
      else if (source === "mcp") setMcpServers(await listMCPServers());
      else if (source === "customAgents") {
        setCustomAgents(await listCustomAgents());
      } else if (source === "externalAgents") {
        setExternalAgents(await listAgentCatalog());
      } else if (source === "resources") {
        setResourceIndex(await listAgentResources());
      } else if (source === "library") {
        setLibrary(await listAgentLibrary());
      } else if (source === "memories") {
        setMemories(await listMemories());
      } else {
        setPlugins(await listPlugins());
      }
      if (sourceRequests.current[source] === request) {
        setSourceStates((current) => ({
          ...current,
          [source]: { status: "ready", error: null },
        }));
      }
    } catch (reason) {
      if (sourceRequests.current[source] !== request) return;
      setSourceStates((current) => ({
        ...current,
        [source]: {
          status: "error",
          error: reason instanceof Error ? reason.message : "部分资源加载失败",
        },
      }));
    }
  }, []);

  useEffect(() => {
    for (const source of RESOURCE_SOURCE_IDS) void loadSource(source);
  }, [loadSource]);

  const refreshMemories = () => {
    void loadSource("memories");
  };

  const refreshLibrary = async () => {
    const next = await listAgentLibrary();
    setLibrary(next);
  };

  const selectSection = (next: ResourceSectionId) => {
    router.replace(resourceSectionHref(next), { scroll: false });
  };

  const installedExternal = useMemo(
    () => externalAgents.filter((agent) => agent.installed),
    [externalAgents]
  );
  const localResources = useMemo(
    () => resourceIndex?.resources ?? [],
    [resourceIndex?.resources]
  );
  const needle = query.trim().toLowerCase();

  const sectionCounts = useMemo(() => {
    const ready = (...sources: ResourceSourceId[]) =>
      sources.every((source) => sourceStates[source].status === "ready");
    const countKind = (kind: AgentLibraryKind) =>
      ready("resources", "library")
        ? localResources.filter((item) => item.kind === kind).length +
          library.filter((item) => item.kind === kind).length
        : null;
    return {
      agents: ready("externalAgents", "customAgents")
        ? installedExternal.length + customAgents.length
        : null,
      instructions: countKind("instructions"),
      memory: ready("memories") ? memories.length : null,
      mcp:
        ready("mcp", "library")
          ? mcpServers.length +
            library.filter((item) => item.kind === "mcp").length
          : null,
      skills:
        ready("skills", "library")
          ? (skills?.skills.length ?? 0) +
            library.filter((item) => item.kind === "skills").length
          : null,
      hooks: countKind("hooks"),
      environment: countKind("env"),
      subagents: countKind("subagents"),
      commands: countKind("commands"),
      plugins:
        ready("plugins", "library")
          ? plugins.length +
            library.filter((item) => item.kind === "plugins").length
          : null,
    } satisfies Record<ResourceSectionId, number | null>;
  }, [
    customAgents.length,
    installedExternal.length,
    library,
    localResources,
    mcpServers.length,
    memories.length,
    plugins.length,
    sourceStates,
    skills?.skills.length,
  ]);

  const syncAllLibrary = async () => {
    const confirmed = window.confirm(
      "同步会把资源库中的绑定写入各 Agent 配置，可能覆盖已托管的配置段。继续？"
    );
    if (!confirmed) return;
    setSyncBusy(true);
    setError(null);
    setNotice(null);
    setSyncResult(null);
    try {
      const result = await syncAgentLibrary();
      await refreshLibrary();
      setSyncResult(result);
      if (result.errors.length === 0) {
        setNotice(`已同步 ${result.synced} 个资源绑定`);
      }
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "同步资源失败");
    } finally {
      setSyncBusy(false);
    }
  };

  const toggleBackups = async () => {
    if (backupsOpen) {
      setBackupsOpen(false);
      return;
    }
    setBackupBusy(true);
    setError(null);
    setNotice(null);
    try {
      setBackups(await listAgentBackups());
      setBackupsOpen(true);
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "读取备份失败");
    } finally {
      setBackupBusy(false);
    }
  };

  const exportBackupArchive = async () => {
    setBackupBusy(true);
    setError(null);
    setNotice(null);
    try {
      const payload = await exportAgentBackups();
      const blob = new Blob([JSON.stringify(payload, null, 2)], {
        type: "application/json",
      });
      const url = URL.createObjectURL(blob);
      const link = document.createElement("a");
      link.href = url;
      link.download = `opentalos-agent-backups-${new Date()
        .toISOString()
        .slice(0, 10)}.json`;
      link.click();
      URL.revokeObjectURL(url);
      setNotice("备份归档已导出");
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "导出备份失败");
    } finally {
      setBackupBusy(false);
    }
  };

  const importBackupArchive = async (file: File) => {
    setBackupBusy(true);
    setError(null);
    setNotice(null);
    try {
      const payload = JSON.parse(await file.text()) as Record<string, unknown>;
      const result = await importAgentBackups(payload);
      setBackups(await listAgentBackups());
      setNotice(`已导入 ${result.imported} 份备份`);
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "导入备份失败");
    } finally {
      setBackupBusy(false);
    }
  };

  const restoreBackups = async (backupId: string, agentName: string) => {
    if (!window.confirm(`恢复 ${agentName} 的这个备份？当前配置会被覆盖。`)) {
      return;
    }
    setBackupBusy(true);
    setError(null);
    setNotice(null);
    try {
      await restoreAgentBackup(backupId);
      const [nextLibrary, nextResources, nextBackups] = await Promise.all([
        listAgentLibrary(),
        listAgentResources(),
        listAgentBackups(),
      ]);
      setLibrary(nextLibrary);
      setResourceIndex(nextResources);
      setBackups(nextBackups);
      setNotice(`已恢复 ${agentName} 的托管前配置`);
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "恢复配置失败");
    } finally {
      setBackupBusy(false);
    }
  };

  const toggleSkill = async (name: string, added: boolean) => {
    if (!skills) return;
    setError(null);
    try {
      if (added) await removeMySkill(name);
      else await addMySkill(name);
      setSkills({
        ...skills,
        skills: skills.skills.map((skill) =>
          skill.name === name ? { ...skill, added: !added } : skill
        ),
      });
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "更新技能失败");
    }
  };

  const toggleMcp = async (server: MCPServer) => {
    setError(null);
    try {
      const updated = await setMCPServerEnabled(server.id, !server.enabled);
      setMcpServers((current) =>
        current.map((item) => (item.id === server.id ? updated : item))
      );
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "更新 MCP 失败");
    }
  };

  const addMemory = async (content: string, importance: number) => {
    setError(null);
    try {
      const memory = await createMemory(content, importance);
      setMemories((current) => [memory, ...current]);
      return true;
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "添加记忆失败");
      return false;
    }
  };

  const removeMemory = async (id: number) => {
    setError(null);
    try {
      await deleteMemory(id);
      setMemories((current) => current.filter((item) => item.id !== id));
      return true;
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "删除记忆失败");
      return false;
    }
  };

  const forgetMemorySet = async (
    strategy: "importance_based" | "time_based" | "capacity_based"
  ) => {
    if (!window.confirm("确认执行批量遗忘？")) return;
    setError(null);
    try {
      await forgetMemories({ strategy });
      refreshMemories();
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "遗忘失败");
    }
  };

  const consolidateMemorySet = async () => {
    if (!window.confirm("确认整合相似记忆？")) return;
    setError(null);
    try {
      await consolidateMemories();
      refreshMemories();
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "整合失败");
    }
  };

  const importSkill = async (name: string) => {
    setError(null);
    try {
      const detail = await getSkillDetail(name);
      const main = detail.files.find((file) => file.path === "SKILL.md");
      const rawSkill = detail.frontmatter_yaml
        ? `---\n${detail.frontmatter_yaml}\n---\n${main?.content ?? ""}`
        : main?.content ?? detail.description;
      const files = detail.files.map((file) =>
        file.path === "SKILL.md"
          ? { path: file.path, content: rawSkill }
          : file.content === null
            ? { path: file.path, content_b64: file.content_b64 }
            : { path: file.path, content: file.content }
      );
      const metadata = { files, directories: detail.directories };
      const existing = library.find(
        (item) => item.kind === "skills" && item.name === name
      );
      if (existing) {
        if (
          !window.confirm(
            `资源库已有同名技能「${name}」，是否用市场版本覆盖并重新应用到已绑定的 Agent？`
          )
        ) {
          return;
        }
        await updateAgentLibraryItem(existing.id, {
          content: rawSkill,
          metadata,
        });
        const agentIds = existing.bindings.map(
          (binding) => binding.agent_id
        );
        if (agentIds.length > 0) {
          const result = await applyAgentLibraryItemToAgents(
            existing.id,
            agentIds
          );
          if (result.errors.length > 0) {
            throw new Error(
              `部分 Agent 同步失败：${result.errors
                .slice(0, 3)
                .map((item) => item.agent_id)
                .join("、")}`
            );
          }
        }
      } else {
        await createAgentLibraryItem({
          kind: "skills",
          name,
          content: rawSkill,
          metadata,
        });
      }
      await refreshLibrary();
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "导入技能失败");
    }
  };

  const libraryKind = LIBRARY_SECTIONS[section];
  const currentNav = RESOURCE_NAV_ITEMS.find((item) => item.id === section);
  const visibleNavGroups = RESOURCE_NAV_GROUPS.map((group) => ({
    ...group,
    items: group.items.filter(
      (item) =>
        item.id === section ||
        sectionCounts[item.id] === null ||
        (sectionCounts[item.id] ?? 0) > 0
    ),
  })).filter((group) => group.items.length > 0);
  const emptyNav = RESOURCE_NAV_ITEMS.filter(
    (item) => item.id !== section && sectionCounts[item.id] === 0
  );

  return (
    <section className="p-6">
      <ManagementPageHeader
        description="统一管理 Agent、指令、记忆、MCP、技能、插件和专属资源。"
        actions={
          <>
            <button
              type="button"
              onClick={() => void syncAllLibrary()}
              disabled={syncBusy || backupBusy}
              className="rounded-lg border border-border px-3 py-1.5 text-sm hover:bg-sidebar disabled:opacity-40"
            >
              {syncBusy ? "同步中…" : "同步全部 Agent"}
            </button>
            <button
              type="button"
              onClick={() => void toggleBackups()}
              disabled={backupBusy}
              className="rounded-lg border border-border px-3 py-1.5 text-sm hover:bg-sidebar disabled:opacity-40"
            >
              {backupBusy ? "读取中…" : backupsOpen ? "关闭备份" : "备份与恢复"}
            </button>
          </>
        }
      />

      {notice && <p className="mb-3 text-sm text-emerald-600">{notice}</p>}
      {syncResult && syncResult.errors.length > 0 && (
        <div className="mb-3 rounded-lg border border-amber-300 bg-amber-50 p-3 text-xs text-amber-900">
          <p className="font-medium">
            已同步 {syncResult.synced} 个绑定，{syncResult.errors.length} 个失败
          </p>
          <ul className="mt-1 space-y-0.5">
            {syncResult.errors.slice(0, 5).map((item) => (
              <li key={`${item.agent_id}:${item.item_id}`}>
                {item.agent_id} · {item.error}
              </li>
            ))}
            {syncResult.errors.length > 5 && (
              <li>…还有 {syncResult.errors.length - 5} 个</li>
            )}
          </ul>
          <button
            type="button"
            onClick={() => void syncAllLibrary()}
            className="mt-2 rounded border border-amber-400 bg-white px-2 py-0.5 hover:bg-amber-100"
          >
            重试
          </button>
        </div>
      )}

      {backupsOpen && (
        <BackupsPanel
          backups={backups}
          busy={backupBusy}
          onRestore={(backupId, agentName) =>
            void restoreBackups(backupId, agentName)
          }
          onExport={() => void exportBackupArchive()}
          onImport={(file) => void importBackupArchive(file)}
        />
      )}

      <div className="grid min-h-[620px] gap-5 lg:grid-cols-[210px_minmax(0,1fr)]">
        <ResourceNavigation
          groups={visibleNavGroups}
          emptyItems={emptyNav}
          active={section}
          counts={sectionCounts}
          showEmpty={showEmptySections}
          onToggleEmpty={() => setShowEmptySections((open) => !open)}
          onSelect={selectSection}
        />

        <div className="min-w-0">
          {(section === "mcp" || section === "skills") && (
            <div className="mb-4 flex justify-end">
              <Link
                href={section === "mcp" ? "/mcp" : "/skills"}
                className="inline-flex items-center gap-1 rounded-lg border border-border px-3 py-1.5 text-sm hover:bg-sidebar"
              >
                打开完整页面 <ExternalLinkIcon width={13} height={13} />
              </Link>
            </div>
          )}

          <div className="mb-4">
            <h1 className="text-lg font-semibold">
              {currentNav?.label ?? "资源"}
            </h1>
            <p className="mt-1 text-xs text-text-secondary">
              {SECTION_SCOPES[section]}
            </p>
          </div>

          <label className="mb-4 flex items-center gap-2 rounded-lg border border-border bg-surface px-3 py-2">
            <SearchIcon className="shrink-0 text-text-secondary" />
            <input
              value={query}
              onChange={(event) => setQuery(event.target.value)}
              placeholder={`搜索${currentNav?.label ?? "资源"}`}
              className="min-w-0 flex-1 bg-transparent text-sm outline-none"
            />
          </label>

          {error && (
            <div className="mb-3 flex items-start justify-between gap-3 rounded-lg border border-red-300 bg-red-50 px-3 py-2 text-sm text-red-700">
              <p className="min-w-0 break-words">{error}</p>
              <button
                type="button"
                onClick={() => setError(null)}
                className="shrink-0 text-xs underline"
              >
                隐藏错误
              </button>
            </div>
          )}

          {section === "agents" && (
            <ResourceSourceBoundary
              sources={["externalAgents", "customAgents", "resources"]}
              states={sourceStates}
              onRetry={(source) => void loadSource(source)}
            >
              <AgentsPanel
                agents={installedExternal}
                customAgents={customAgents}
                localResources={localResources}
                query={needle}
              />
            </ResourceSourceBoundary>
          )}

          {section === "memory" && (
            <ResourceSourceBoundary
              sources={["memories"]}
              states={sourceStates}
              onRetry={(source) => void loadSource(source)}
            >
              <MemoryPanel
                memories={memories}
                query={needle}
                onAdd={addMemory}
                onDelete={removeMemory}
                onForget={forgetMemorySet}
                onConsolidate={consolidateMemorySet}
              />
            </ResourceSourceBoundary>
          )}

          {section === "mcp" && (
            <ResourceSourceBoundary
              sources={["mcp"]}
              states={sourceStates}
              onRetry={(source) => void loadSource(source)}
            >
              <MCPPanel
                servers={mcpServers}
                query={needle}
                onToggle={toggleMcp}
                onImport={async (server) => {
                  setError(null);
                  try {
                    const item = await createAgentLibraryItem({
                      kind: "mcp",
                      name: server.name,
                      content: JSON.stringify(server.config),
                    });
                    setLibrary((current) => [item, ...current]);
                  } catch (reason) {
                    setError(
                      reason instanceof Error
                        ? reason.message
                        : "导入 MCP 资源失败"
                    );
                  }
                }}
              />
            </ResourceSourceBoundary>
          )}

          {section === "skills" && (
            <ResourceSourceBoundary
              sources={["skills"]}
              states={sourceStates}
              onRetry={(source) => void loadSource(source)}
            >
              <SkillsPanel
                skills={skills?.skills ?? []}
                query={needle}
                onToggle={toggleSkill}
                onImport={importSkill}
              />
            </ResourceSourceBoundary>
          )}

          {section === "plugins" && (
            <ResourceSourceBoundary
              sources={["plugins"]}
              states={sourceStates}
              onRetry={(source) => void loadSource(source)}
            >
              <PluginsPanel plugins={plugins} query={needle} />
            </ResourceSourceBoundary>
          )}

          {libraryKind && (
            <ResourceSourceBoundary
              sources={["resources", "library", "externalAgents"]}
              states={sourceStates}
              onRetry={(source) => void loadSource(source)}
            >
              <LibraryResourcePanel
                key={libraryKind}
                kind={libraryKind}
                query={needle}
                localResources={localResources.filter(
                  (item) => item.kind === libraryKind
                )}
                libraryItems={library.filter(
                  (item) => item.kind === libraryKind
                )}
                agents={installedExternal}
                onCreate={async (name, content) => {
                  setError(null);
                  const item = await createAgentLibraryItem({
                    kind: libraryKind,
                    name,
                    content,
                  });
                  setLibrary((current) => [item, ...current]);
                  return item;
                }}
                onUpdate={async (itemId, name, content) => {
                  setError(null);
                  const item = await updateAgentLibraryItem(itemId, {
                    name,
                    content,
                  });
                  setLibrary((current) =>
                    current.map((entry) =>
                      entry.id === item.id ? item : entry
                    )
                  );
                  return item;
                }}
                onMove={async (itemId, direction) => {
                  setError(null);
                  await moveAgentLibraryItem(itemId, direction);
                  await refreshLibrary();
                }}
                onDelete={async (itemId) => {
                  setError(null);
                  await deleteAgentLibraryItem(itemId);
                  setLibrary((current) =>
                    current.filter((item) => item.id !== itemId)
                  );
                }}
                onApply={async (agentId, itemId) => {
                  setError(null);
                  await applyAgentLibraryItem(agentId, itemId);
                  await refreshLibrary();
                }}
                onRemove={async (agentId, itemId) => {
                  setError(null);
                  await removeAgentLibraryItem(agentId, itemId);
                  await refreshLibrary();
                }}
                onApplyMany={async (itemId, agentIds) => {
                  setError(null);
                  const result = await applyAgentLibraryItemToAgents(
                    itemId,
                    agentIds
                  );
                  await refreshLibrary();
                  if (result.errors.length > 0) {
                    throw new Error(
                      `部分 Agent 同步失败：${result.errors
                        .slice(0, 3)
                        .map((item) => item.agent_id)
                        .join("、")}`
                    );
                  }
                }}
                onError={setError}
              />
            </ResourceSourceBoundary>
          )}
        </div>
      </div>
    </section>
  );
}
