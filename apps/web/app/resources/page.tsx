"use client";

import Link from "next/link";
import { useEffect, useMemo, useState, type ComponentType } from "react";

import {
  addMySkill,
  listCustomAgents,
  getSkillDetail,
  listSkills,
  removeMySkill,
  type CustomAgent,
  type SkillsResponse,
} from "@/lib/api";
import {
  applyAgentLibraryItem,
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
  type AgentLocalResource,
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
import {
  EmptyState,
  ManagementPageHeader,
} from "@/components/ui/ManagementPage";
import {
  BrainIcon,
  ExternalLinkIcon,
  FileTextIcon,
  KeyIcon,
  PlugIcon,
  SearchIcon,
  ServerIcon,
  SparklesIcon,
  TerminalIcon,
  TrashIcon,
  UsersIcon,
  type IconProps,
} from "@/components/ui/icons";
import { PageSkeleton } from "@/components/ui/PageSkeleton";

type SectionId =
  | "agents"
  | "instructions"
  | "memory"
  | "mcp"
  | "skills"
  | "hooks"
  | "environment"
  | "subagents"
  | "commands"
  | "plugins";

interface NavItem {
  id: SectionId;
  label: string;
  icon: ComponentType<IconProps>;
}

const GENERAL_NAV: NavItem[] = [
  { id: "agents", label: "所有 Agent", icon: UsersIcon },
  { id: "instructions", label: "指令", icon: FileTextIcon },
  { id: "memory", label: "记忆", icon: BrainIcon },
  { id: "mcp", label: "MCP 服务器", icon: ServerIcon },
  { id: "skills", label: "技能", icon: SparklesIcon },
  { id: "hooks", label: "Hooks", icon: PlugIcon },
  { id: "environment", label: "环境变量", icon: KeyIcon },
  { id: "subagents", label: "子代理", icon: UsersIcon },
  { id: "commands", label: "斜杠命令", icon: TerminalIcon },
  { id: "plugins", label: "OpenTalos 插件", icon: PlugIcon },
];

const LIBRARY_SECTIONS: Partial<Record<SectionId, AgentLibraryKind>> = {
  instructions: "instructions",
  mcp: "mcp",
  skills: "skills",
  hooks: "hooks",
  environment: "env",
  subagents: "subagents",
  commands: "commands",
};

export default function ResourcesPage() {
  const [section, setSection] = useState<SectionId>("agents");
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
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const refreshMemories = () => {
    void listMemories()
      .then(setMemories)
      .catch(() => setMemories([]));
  };

  useEffect(() => {
    void Promise.allSettled([
      listSkills(),
      listMCPServers(),
      listCustomAgents(),
      listAgentCatalog(),
      listAgentResources(),
      listAgentLibrary(),
      listMemories(),
      listPlugins(),
    ]).then((results) => {
      const [
        nextSkills,
        nextMcp,
        nextCustom,
        nextExternal,
        nextResources,
        nextLibrary,
        nextMemories,
        nextPlugins,
      ] = results;
      if (nextSkills.status === "fulfilled") setSkills(nextSkills.value);
      else setSkills({ reachable: false, skills: [], error: "无法读取技能" });
      if (nextMcp.status === "fulfilled") setMcpServers(nextMcp.value);
      if (nextCustom.status === "fulfilled") setCustomAgents(nextCustom.value);
      if (nextExternal.status === "fulfilled") setExternalAgents(nextExternal.value);
      if (nextResources.status === "fulfilled") setResourceIndex(nextResources.value);
      else setResourceIndex({ home: "", resources: [], agents: [] });
      if (nextLibrary.status === "fulfilled") setLibrary(nextLibrary.value);
      if (nextMemories.status === "fulfilled") setMemories(nextMemories.value);
      if (nextPlugins.status === "fulfilled") setPlugins(nextPlugins.value);

      const failed = results.find((result) => result.status === "rejected");
      if (failed?.status === "rejected") {
        setError(
          failed.reason instanceof Error
            ? failed.reason.message
            : "部分资源加载失败"
        );
      }
      setLoading(false);
    });
  }, []);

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
    const countKind = (kind: AgentLibraryKind) =>
      localResources.filter((item) => item.kind === kind).length +
      library.filter((item) => item.kind === kind).length;
    return {
      agents: installedExternal.length + customAgents.length,
      instructions: countKind("instructions"),
      memory: memories.length,
      mcp: mcpServers.length,
      skills: skills?.skills.length ?? 0,
      hooks: countKind("hooks"),
      environment: countKind("env"),
      subagents: countKind("subagents"),
      commands: countKind("commands"),
      plugins: plugins.length,
    } satisfies Record<SectionId, number>;
  }, [
    customAgents.length,
    installedExternal.length,
    library,
    localResources,
    mcpServers.length,
    memories.length,
    plugins.length,
    skills?.skills.length,
  ]);

  const syncAllLibrary = async () => {
    const confirmed = window.confirm(
      "同步会把资源库中的绑定写入各 Agent 配置，可能覆盖已托管的配置段。继续？"
    );
    if (!confirmed) return;
    setSyncBusy(true);
    setNotice(null);
    setSyncResult(null);
    try {
      const result = await syncAgentLibrary();
      const refreshed = await listAgentLibrary();
      setLibrary(refreshed);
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
    try {
      const memory = await createMemory(content, importance);
      setMemories((current) => [memory, ...current]);
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "添加记忆失败");
    }
  };

  const removeMemory = async (id: number) => {
    try {
      await deleteMemory(id);
      setMemories((current) => current.filter((item) => item.id !== id));
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "删除记忆失败");
    }
  };

  const forgetMemorySet = async (strategy: "importance_based" | "time_based" | "capacity_based") => {
    if (!window.confirm("确认执行批量遗忘？")) return;
    try {
      await forgetMemories({ strategy });
      refreshMemories();
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "遗忘失败");
    }
  };

  const consolidateMemorySet = async () => {
    if (!window.confirm("确认整合相似记忆？")) return;
    try {
      await consolidateMemories();
      refreshMemories();
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "整合失败");
    }
  };

  if (loading || !skills || !resourceIndex) return <PageSkeleton />;

  const libraryKind = LIBRARY_SECTIONS[section];
  const currentNav = GENERAL_NAV.find((item) => item.id === section);
  const visibleNav = GENERAL_NAV.filter(
    (item) => item.id === section || (sectionCounts[item.id] ?? 0) > 0
  );
  const emptyNav = GENERAL_NAV.filter(
    (item) => item.id !== section && (sectionCounts[item.id] ?? 0) === 0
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
          <p className="font-medium">已同步 {syncResult.synced} 个绑定，{syncResult.errors.length} 个失败</p>
          <ul className="mt-1 space-y-0.5">
            {syncResult.errors.slice(0, 5).map((item) => (
              <li key={`${item.agent_id}:${item.item_id}`}>
                {item.agent_id} · {item.error}
              </li>
            ))}
            {syncResult.errors.length > 5 && <li>…还有 {syncResult.errors.length - 5} 个</li>}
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
          onRestore={(backupId, agentName) => void restoreBackups(backupId, agentName)}
          onExport={() => void exportBackupArchive()}
          onImport={(file) => void importBackupArchive(file)}
        />
      )}

      <div className="grid min-h-[620px] gap-5 lg:grid-cols-[210px_minmax(0,1fr)]">
        <nav className="border-b border-border pb-4 lg:border-b-0 lg:border-r lg:pb-0 lg:pr-4">
          <NavGroup title="Agent" items={visibleNav} active={section} counts={sectionCounts} onSelect={setSection} />
          {emptyNav.length > 0 && (
            <div className="mt-3 border-t border-border pt-2">
              <button
                type="button"
                onClick={() => setShowEmptySections((open) => !open)}
                aria-expanded={showEmptySections}
                className="flex w-full items-center justify-between rounded-lg px-2.5 py-1.5 text-left text-[11px] text-text-secondary hover:bg-surface"
              >
                <span>未发现资源</span>
                <span>{emptyNav.length}</span>
              </button>
              {showEmptySections && (
                <div className="mt-1 space-y-0.5">
                  {emptyNav.map((item) => (
                    <button
                      key={item.id}
                      type="button"
                      onClick={() => setSection(item.id)}
                      className="flex w-full items-center gap-2 rounded-lg px-2.5 py-2 text-left text-sm text-text-secondary/60 hover:bg-surface hover:text-text"
                    >
                      <item.icon width={15} height={15} className="shrink-0" />
                      <span className="min-w-0 flex-1 truncate">{item.label}</span>
                      <span className="text-[11px]">0</span>
                    </button>
                  ))}
                </div>
              )}
            </div>
          )}
        </nav>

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

          <label className="mb-4 flex items-center gap-2 rounded-lg border border-border bg-surface px-3 py-2">
            <SearchIcon className="shrink-0 text-text-secondary" />
            <input
              value={query}
              onChange={(event) => setQuery(event.target.value)}
              placeholder={`搜索${currentNav?.label ?? "资源"}`}
              className="min-w-0 flex-1 bg-transparent text-sm outline-none"
            />
          </label>

          {error && <p className="mb-3 text-sm text-red-500">{error}</p>}

          {section === "agents" && (
            <AgentsPanel
              agents={installedExternal}
              customAgents={customAgents}
              localResources={localResources}
              query={needle}
            />
          )}

          {section === "memory" && (
            <MemoryPanel
              memories={memories}
              query={needle}
              onAdd={addMemory}
              onDelete={removeMemory}
              onForget={forgetMemorySet}
              onConsolidate={consolidateMemorySet}
            />
          )}

          {section === "mcp" && (
            <MCPPanel
              servers={mcpServers}
              query={needle}
              onToggle={toggleMcp}
              onImport={async (server) => {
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
          )}

          {section === "skills" && (
            <SkillsPanel
              skills={skills.skills}
              query={needle}
              onToggle={toggleSkill}
              onImport={async (name) => {
                try {
                  const detail = await getSkillDetail(name);
                  const main = detail.files.find(
                    (file) => file.path === "SKILL.md"
                  );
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
                  const content = rawSkill;
                  const metadata = {
                    files,
                    directories: detail.directories,
                  };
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
                      content,
                      metadata,
                    });
                    for (const binding of existing.bindings) {
                      await applyAgentLibraryItem(binding.agent_id, existing.id);
                    }
                  } else {
                    await createAgentLibraryItem({
                      kind: "skills",
                      name,
                      content,
                      metadata,
                    });
                  }
                  setLibrary(await listAgentLibrary());
                } catch (reason) {
                  setError(
                    reason instanceof Error
                      ? reason.message
                      : "导入技能失败"
                  );
                }
              }}
            />
          )}

          {section === "plugins" && (
            <PluginsPanel plugins={plugins} query={needle} />
          )}

          {libraryKind && (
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
                const item = await createAgentLibraryItem({
                  kind: libraryKind,
                  name,
                  content,
                });
                setLibrary((current) => [item, ...current]);
                return item;
              }}
              onUpdate={async (itemId, name, content) => {
                const item = await updateAgentLibraryItem(itemId, {
                  name,
                  content,
                });
                setLibrary((current) =>
                  current.map((entry) => (entry.id === item.id ? item : entry))
                );
                return item;
              }}
              onMove={async (itemId, direction) => {
                await moveAgentLibraryItem(itemId, direction);
                setLibrary(await listAgentLibrary());
              }}
              onDelete={async (itemId) => {
                await deleteAgentLibraryItem(itemId);
                setLibrary((current) =>
                  current.filter((item) => item.id !== itemId)
                );
              }}
              onApply={async (agentId, itemId) => {
                await applyAgentLibraryItem(agentId, itemId);
                const refreshed = await listAgentLibrary();
                setLibrary(refreshed);
              }}
              onRemove={async (agentId, itemId) => {
                await removeAgentLibraryItem(agentId, itemId);
                const refreshed = await listAgentLibrary();
                setLibrary(refreshed);
              }}
              onError={setError}
            />
          )}

        </div>
      </div>
    </section>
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

function BackupsPanel({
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
                    <span className="min-w-0 flex-1 truncate font-mono" title={item.path}>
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

function NavGroup({
  title,
  items,
  active,
  counts,
  onSelect,
}: {
  title: string;
  items: NavItem[];
  active: SectionId;
  counts: Record<SectionId, number>;
  onSelect: (id: SectionId) => void;
}) {
  return (
    <div>
      <p className="mb-1 px-2 text-[11px] font-medium text-text-secondary">
        {title}
      </p>
      <div className="space-y-0.5">
        {items.map((item) => (
          <button
            key={item.id}
            type="button"
            onClick={() => onSelect(item.id)}
            aria-current={active === item.id ? "page" : undefined}
            className={`flex w-full items-center gap-2 rounded-lg px-2.5 py-2 text-left text-sm focus-visible:outline focus-visible:outline-2 focus-visible:outline-accent/50 ${
              active === item.id
                ? "bg-surface font-medium text-text shadow-sm"
                : "text-text-secondary hover:bg-surface hover:text-text"
            }`}
          >
            <item.icon width={15} height={15} className="shrink-0" />
            <span className="min-w-0 flex-1 truncate">{item.label}</span>
            <span className="text-[11px] text-text-secondary">
              {counts[item.id]}
            </span>
          </button>
        ))}
      </div>
    </div>
  );
}

function AgentsPanel({
  agents,
  customAgents,
  localResources,
  query,
}: {
  agents: AgentPlatformAgent[];
  customAgents: CustomAgent[];
  localResources: AgentLocalResource[];
  query: string;
}) {
  const [typeFilter, setTypeFilter] = useState<"all" | "external" | "custom">("all");
  const [configFilter, setConfigFilter] = useState<"all" | "configured" | "unconfigured">("all");
  const [sortBy, setSortBy] = useState<"name" | "version" | "resources">("name");
  const [view, setView] = useState<"cards" | "list">("cards");

  const items = [
    ...agents.map((agent) => ({
      id: agent.id,
      name: agent.name,
      version: agent.version,
      description: agent.compatibility_path,
      capabilities: agent.capabilities,
      resourceCount: localResources.filter((item) => item.agent_id === agent.id).length,
      external: true,
      configured: agent.configuration_ready && Boolean(agent.binding),
      canConfigure: agent.supports_configuration,
      path: agent.config_path ?? agent.install_path ?? "",
    })),
    ...customAgents.map((agent) => ({
      id: agent.id,
      name: agent.name,
      version: null,
      description: agent.description,
      capabilities: agent.skills,
      resourceCount: 0,
      external: false,
      configured: false,
      canConfigure: false,
      path: "",
    })),
  ]
    .filter((agent) => {
      if (!query) return true;
      return `${agent.name} ${agent.description} ${agent.capabilities.join(" ")} ${agent.path}`
        .toLowerCase()
        .includes(query);
    })
    .filter((agent) => typeFilter === "all" || (typeFilter === "external" ? agent.external : !agent.external))
    .filter((agent) => {
      if (configFilter === "all") return true;
      return configFilter === "configured" ? agent.configured : !agent.configured;
    })
    .sort((left, right) => {
      if (sortBy === "resources") return right.resourceCount - left.resourceCount;
      if (sortBy === "version") return (right.version ?? "").localeCompare(left.version ?? "");
      return left.name.localeCompare(right.name);
    });

  if (items.length === 0) {
    return (
      <EmptyState
        title={query ? "没有匹配的 Agent" : "还没有可管理的 Agent"}
        description={query ? "试试清除搜索或放宽筛选条件。" : "先到 Agent 页面发现本机安装的 Agent。"}
        action={
          query ? undefined : (
            <Link href="/agents" className="rounded-lg border border-border px-3 py-1.5 text-sm hover:bg-sidebar">
              去发现 Agent
            </Link>
          )
        }
      />
    );
  }

  const toolbar = (
    <div className="mb-3 flex flex-wrap items-center gap-2 text-xs text-text-secondary">
      <select
        value={typeFilter}
        onChange={(event) => setTypeFilter(event.target.value as typeof typeFilter)}
        className="rounded-lg border border-border bg-surface px-2 py-1 text-xs"
        aria-label="Agent 类型"
      >
        <option value="all">全部类型</option>
        <option value="external">本机 Agent</option>
        <option value="custom">OpenTalos 自建</option>
      </select>
      <select
        value={configFilter}
        onChange={(event) => setConfigFilter(event.target.value as typeof configFilter)}
        className="rounded-lg border border-border bg-surface px-2 py-1 text-xs"
        aria-label="配置状态"
      >
        <option value="all">全部状态</option>
        <option value="configured">已配置</option>
        <option value="unconfigured">未配置</option>
      </select>
      <select
        value={sortBy}
        onChange={(event) => setSortBy(event.target.value as typeof sortBy)}
        className="rounded-lg border border-border bg-surface px-2 py-1 text-xs"
        aria-label="排序"
      >
        <option value="name">按名称</option>
        <option value="version">按版本</option>
        <option value="resources">按资源数</option>
      </select>
      <span className="flex-1" />
      <div className="flex rounded-lg border border-border p-0.5">
        {(["cards", "list"] as const).map((mode) => (
          <button
            key={mode}
            type="button"
            onClick={() => setView(mode)}
            aria-pressed={view === mode}
            className={`rounded px-2 py-0.5 text-xs ${view === mode ? "bg-sidebar text-text" : "text-text-secondary hover:text-text"}`}
          >
            {mode === "cards" ? "卡片" : "列表"}
          </button>
        ))}
      </div>
    </div>
  );

  const actions = (agent: (typeof items)[number]) => (
    <div className="flex shrink-0 gap-1">
      {agent.external && agent.canConfigure && (
        <Link
          href={`/agents?focus=${encodeURIComponent(agent.id)}`}
          className="rounded border border-border px-2 py-0.5 text-[11px] hover:bg-sidebar"
        >
          配置
        </Link>
      )}
      <Link href="/agents" className="rounded border border-border px-2 py-0.5 text-[11px] hover:bg-sidebar">
        详情
      </Link>
    </div>
  );

  if (view === "list") {
    return (
      <div>
        {toolbar}
        <div className="divide-y divide-border overflow-hidden rounded-lg border border-border bg-surface">
          {items.map((agent) => (
            <div key={`${agent.external ? "external" : "custom"}:${agent.id}`} className="flex items-center gap-3 px-4 py-2 text-sm">
              <TerminalIcon width={15} height={15} className="shrink-0 text-text-secondary" />
              <span data-no-i18n className="min-w-0 flex-1 truncate font-medium">{agent.name}</span>
              <span className="shrink-0 text-[11px] text-text-secondary">
                {agent.version ? `v${agent.version}` : agent.external ? "本机" : "自建"}
              </span>
              <span className={`shrink-0 text-[11px] ${agent.external && agent.configured ? "text-emerald-600" : "text-amber-600"}`}>
                {agent.external ? (agent.configured ? "已配置" : "未配置") : "自建"}
              </span>
              <span className="hidden w-24 shrink-0 text-right text-[11px] text-text-secondary md:inline">
                {agent.resourceCount > 0 ? `${agent.resourceCount} 资源` : ""}
              </span>
              {actions(agent)}
            </div>
          ))}
        </div>
      </div>
    );
  }

  return (
    <div>
      {toolbar}
      <div className="grid gap-2 md:grid-cols-2 xl:grid-cols-3">
        {items.map((agent) => (
          <div
            key={`${agent.external ? "external" : "custom"}:${agent.id}`}
            className="flex h-full flex-col rounded-lg border border-border bg-surface p-4 hover:border-text-secondary"
          >
            <div className="flex items-start gap-2">
              <TerminalIcon width={16} height={16} className="mt-0.5 shrink-0 text-text-secondary" />
              <div className="min-w-0 flex-1">
                <div className="flex items-center justify-between gap-2">
                  <Link href="/agents" data-no-i18n className="min-w-0 truncate text-sm font-medium hover:underline">
                    {agent.name}
                  </Link>
                  {agent.version ? (
                    <span className="shrink-0 text-[11px] text-text-secondary">v{agent.version}</span>
                  ) : (
                    <span className="shrink-0 rounded-full bg-sidebar px-1.5 py-0.5 text-[10px] text-text-secondary">
                      {agent.external ? "本机" : "自建"}
                    </span>
                  )}
                </div>
                <div className="mt-1 flex items-center gap-2 text-[10px] text-text-secondary">
                  {agent.external ? (
                    <span className={agent.configured ? "text-emerald-600" : "text-amber-600"}>
                      {agent.configured ? "已配置" : "未配置"}
                    </span>
                  ) : (
                    <span>OpenTalos 自建</span>
                  )}
                  {agent.resourceCount > 0 && <span>{agent.resourceCount} 个本地资源</span>}
                </div>
              </div>
            </div>
            <p data-no-i18n title={agent.description} className="mt-2 line-clamp-2 min-h-8 text-xs text-text-secondary">
              {agent.description}
            </p>
            <div className="mt-auto flex items-end justify-between gap-2 pt-2">
              <p className="min-w-0 truncate text-[11px] text-text-secondary">
                {agent.capabilities.slice(0, 3).join(" · ")}
                {agent.capabilities.length > 3 ? ` +${agent.capabilities.length - 3}` : ""}
              </p>
              {actions(agent)}
            </div>
          </div>
        ))}
      </div>
    </div>
  );
}

function MemoryPanel({
  memories,
  query,
  onAdd,
  onDelete,
  onForget,
  onConsolidate,
}: {
  memories: Memory[];
  query: string;
  onAdd: (content: string, importance: number) => Promise<void>;
  onDelete: (id: number) => Promise<void>;
  onForget: (
    strategy: "importance_based" | "time_based" | "capacity_based"
  ) => Promise<void>;
  onConsolidate: () => Promise<void>;
}) {
  const [adding, setAdding] = useState(false);
  const [content, setContent] = useState("");
  const [importance, setImportance] = useState(0.5);
  const filtered = memories.filter(
    (memory) => !query || memory.content.toLowerCase().includes(query)
  );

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
        <div className="grid gap-2 border-y border-border py-3 sm:grid-cols-[minmax(0,1fr)_150px_auto]">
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
            type="button"
            disabled={!content.trim()}
            onClick={() => {
              void onAdd(content.trim(), importance).then(() => {
                setContent("");
                setAdding(false);
              });
            }}
            className="rounded-lg bg-text px-3 py-1.5 text-sm text-white disabled:opacity-40"
          >
            保存
          </button>
        </div>
      )}

      {filtered.length === 0 ? (
        <EmptyState title="还没有记忆" description="对 Agent 说“记住……”，或在这里添加。" />
      ) : (
        <div className="divide-y divide-border border-y border-border">
          {filtered.map((memory) => (
            <div key={memory.id} className="flex items-center gap-3 py-3">
              <div className="min-w-0 flex-1">
                <p data-no-i18n className="text-sm">{memory.content}</p>
                <p className="mt-1 text-[11px] text-text-secondary">
                  重要性 {Math.round(memory.importance * 100)}%
                </p>
              </div>
              <button
                type="button"
                aria-label={`删除记忆：${memory.content}`}
                onClick={() => void onDelete(memory.id)}
                className="rounded-lg p-1.5 text-text-secondary hover:bg-sidebar hover:text-red-500"
              >
                <TrashIcon width={14} height={14} />
              </button>
            </div>
          ))}
        </div>
      )}
    </div>
  );
}

function MCPPanel({
  servers,
  query,
  onToggle,
  onImport,
}: {
  servers: MCPServer[];
  query: string;
  onToggle: (server: MCPServer) => Promise<void>;
  onImport: (server: MCPServer) => Promise<void>;
}) {
  const filtered = servers.filter(
    (server) =>
      !query ||
      `${server.name} ${server.transport} ${server.cached_tools
        .map((tool) => tool.name)
        .join(" ")}`
        .toLowerCase()
        .includes(query)
  );
  if (filtered.length === 0) {
    return <EmptyState title="没有匹配的 MCP Server" description="可在完整 MCP 页面添加连接。" />;
  }
  return (
    <div className="divide-y divide-border border-y border-border">
      {filtered.map((server) => (
        <div key={server.id} className="flex flex-wrap items-center gap-3 py-3">
          <ServerIcon width={16} height={16} className="text-text-secondary" />
          <div className="min-w-0 flex-1">
            <p className="text-sm font-medium">{server.name}</p>
            <p className="mt-0.5 text-xs text-text-secondary">
              {server.transport} · {server.cached_tools.length} 个工具
            </p>
          </div>
          <button
            type="button"
            onClick={() => void onToggle(server)}
            className={`rounded-lg border px-2 py-1 text-xs ${
              server.enabled
                ? "border-emerald-500/30 text-emerald-600"
                : "border-border text-text-secondary"
            }`}
          >
            {server.enabled ? "已启用" : "已停用"}
          </button>
          <button
            type="button"
            onClick={() => void onImport(server)}
            className="rounded-lg border border-border px-2 py-1 text-xs hover:bg-sidebar"
          >
            导入资源库
          </button>
        </div>
      ))}
    </div>
  );
}

function SkillsPanel({
  skills,
  query,
  onToggle,
  onImport,
}: {
  skills: SkillsResponse["skills"];
  query: string;
  onToggle: (name: string, added: boolean) => Promise<void>;
  onImport: (name: string) => Promise<void>;
}) {
  const filtered = skills.filter(
    (skill) =>
      !query ||
      `${skill.name} ${skill.description} ${skill.tags.join(" ")}`
        .toLowerCase()
        .includes(query)
  );
  if (filtered.length === 0) {
    return <EmptyState title="没有匹配的技能" />;
  }
  return (
    <div className="grid gap-2 md:grid-cols-2 xl:grid-cols-3">
      {filtered.map((skill) => (
        <div key={skill.name} className="rounded-lg border border-border bg-surface p-4">
          <div className="flex items-start gap-2">
            <SparklesIcon width={16} height={16} className="mt-0.5 text-text-secondary" />
            <div className="min-w-0 flex-1">
              <p className="truncate text-sm font-medium">{skill.name}</p>
              <p className="mt-1 line-clamp-2 text-xs text-text-secondary">
                <span data-no-i18n>{skill.description}</span>
              </p>
            </div>
          </div>
          <div className="mt-3 flex flex-wrap gap-2">
            <button
              type="button"
              onClick={() => void onToggle(skill.name, skill.added)}
              className={`rounded-md border px-2 py-1 text-xs ${
                skill.added
                  ? "border-emerald-500/30 bg-emerald-500/10 text-emerald-600"
                  : "border-border text-text-secondary hover:bg-sidebar"
              }`}
            >
              {skill.added ? "已添加" : "添加"}
            </button>
            <button
              type="button"
              onClick={() => void onImport(skill.name)}
              className="rounded-md border border-border px-2 py-1 text-xs text-text-secondary hover:bg-sidebar"
            >
              导入资源库
            </button>
          </div>
        </div>
      ))}
    </div>
  );
}

function PluginsPanel({
  plugins,
  query,
}: {
  plugins: PluginRecord[];
  query: string;
}) {
  const filtered = plugins.filter(
    (plugin) =>
      !query ||
      `${plugin.name} $<span data-no-i18n>{plugin.description}</span> ${plugin.type} ${plugin.capabilities.join(" ")}`
        .toLowerCase()
        .includes(query)
  );

  return (
    <div className="space-y-4">
      <Link
        href="/plugins"
        className="flex items-center gap-3 rounded-lg border border-border bg-surface p-4 hover:border-text-secondary"
      >
        <PlugIcon width={17} height={17} className="text-text-secondary" />
        <div className="min-w-0 flex-1">
          <p className="text-sm font-medium">打开 OpenTalos 插件管理</p>
          <p className="mt-0.5 text-xs text-text-secondary">
            发现、安装、校验或启用扩展。
          </p>
        </div>
        <ExternalLinkIcon width={14} height={14} className="text-text-secondary" />
      </Link>

      {filtered.length === 0 ? (
        <EmptyState title="还没有安装插件" />
      ) : (
        <div className="grid gap-2 md:grid-cols-2 xl:grid-cols-3">
          {filtered.map((plugin) => (
            <div
              key={plugin.id}
              className="rounded-lg border border-border bg-surface p-4"
            >
              <div className="flex items-center gap-2">
                <PlugIcon
                  width={16}
                  height={16}
                  className="text-text-secondary"
                />
                <span className="min-w-0 flex-1 truncate text-sm font-medium">
                  {plugin.name}
                </span>
                <span className="text-[11px] text-text-secondary">
                  {plugin.version}
                </span>
              </div>
              <p className="mt-2 line-clamp-2 text-xs text-text-secondary">
                {plugin.description}
              </p>
              <p className="mt-2 text-[11px] text-text-secondary">
                {plugin.type} · {plugin.enabled ? "已启用" : "已停用"}
              </p>
            </div>
          ))}
        </div>
      )}
    </div>
  );
}

function LibraryResourcePanel({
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
  onError: (message: string) => void;
}) {
  // 本机 hooks/env 文件格式各不相同，导入后再编辑容易产生不合法的托管资源；
  // 托管条目本身可以编辑，本机文件只对按独立文件管理的类型开放导入。
  const canImportLocal = ["instructions", "subagents", "commands", "skills"].includes(kind);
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
  const [busy, setBusy] = useState(false);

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
      `${item.name} ${item.content}`.toLowerCase().includes(query)
  );

  const run = async (action: () => Promise<void>) => {
    setBusy(true);
    try {
      await action();
    } catch (reason) {
      onError(reason instanceof Error ? reason.message : "资源操作失败");
    } finally {
      setBusy(false);
    }
  };

  const beginEdit = (item: AgentLibraryItem) => {
    setEditingId(item.id);
    setEditName(item.name);
    setEditContent(item.content);
  };

  const saveEdit = (item: AgentLibraryItem) =>
    run(async () => {
      await onUpdate(item.id, editName.trim(), editContent);
      for (const binding of item.bindings) {
        await onApply(binding.agent_id, item.id);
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
      const { local, existing } = importConflict;
      await onUpdate(existing.id, existing.name, local.content);
      for (const binding of existing.bindings) {
        await onApply(binding.agent_id, existing.id);
      }
      setImportConflict(null);
    });
  };

  const importAsCopy = () => {
    if (!importConflict) return;
    void run(async () => {
      const name = uniqueLibraryName(
        importConflict.local.name,
        libraryItems.map((item) => item.name)
      );
      await onCreate(name, importConflict.local.content);
      setImportConflict(null);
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
        <EmptyState title="还没有资源" description="本机 Agent 中未发现该类型资源，可以在这里添加托管资源。" />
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
                        <span data-no-i18n className="text-sm font-medium">{item.name}</span>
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
                          <p data-no-i18n className="truncate text-sm font-medium">{item.name}</p>
                          <p className="mt-0.5 truncate text-xs text-text-secondary">
                            <span data-no-i18n>{item.content}</span>
                          </p>
                        </div>
                        <button
                          type="button"
                          disabled={busy}
                          aria-label={`上移资源 ${item.name}`}
                          title="上移"
                          onClick={() => void run(() => onMove(item.id, "up"))}
                          className="rounded-lg border border-border px-2 py-1 text-xs hover:bg-sidebar disabled:opacity-40"
                        >
                          ↑
                        </button>
                        <button
                          type="button"
                          disabled={busy}
                          aria-label={`下移资源 ${item.name}`}
                          title="下移"
                          onClick={() => void run(() => onMove(item.id, "down"))}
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
                          onClick={() => void run(() => onDelete(item.id))}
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
                              <label key={agent.id} className="flex items-center gap-1.5">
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
                            onChange={(event) => setEditContent(event.target.value)}
                            rows={8}
                            className="rounded-lg border border-border px-3 py-2 font-mono text-xs"
                          />
                          <div className="flex gap-2">
                            <button
                              type="button"
                              disabled={busy || !editName.trim() || !editContent.trim()}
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
            role="dialog"
            aria-modal="true"
            className="relative z-10 w-full max-w-lg rounded-xl bg-surface p-5 shadow-2xl"
          >
            <h2 className="text-sm font-semibold">资源库已有同名资源</h2>
            <p className="mt-1 text-sm text-text-secondary">
              本机资源 <code>{importConflict.local.name}</code> 与资源库条目同名。
            </p>
            <div className="mt-3 rounded-lg border border-border bg-sidebar/60 p-3 text-xs text-text-secondary">
              <p className="mb-1 font-medium text-text">本机内容</p>
              <p className="line-clamp-3 whitespace-pre-wrap">
                {importConflict.local.content || "（空）"}
              </p>
              <p className="mt-3 mb-1 font-medium text-text">资源库内容</p>
              <p className="line-clamp-3 whitespace-pre-wrap">
                {importConflict.existing.content || "（空）"}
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
    </div>
  );
}
