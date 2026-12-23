"use client";

import { useEffect, useMemo, useState } from "react";

import {
  addRoutingIntent,
  createRoutingGroup,
  deleteRoutingGroup,
  deleteRoutingIntent,
  listControlPlaneModels,
  listRoutingGroups,
  parseWeightedRoutingTargets,
  updateRoutingGroup,
  type ModelDescriptor,
  type RoutingGroup,
  type RoutingMode,
  type RoutingPreference,
} from "@/lib/model-control-api";
import {
  EmptyState,
  ManagementPageHeader,
} from "@/components/ui/ManagementPage";
import { LayoutGridIcon, TrashIcon } from "@/components/ui/icons";
import { PageSkeleton } from "@/components/ui/PageSkeleton";

const MODES: RoutingMode[] = ["order", "rotate", "usage", "smart", "pace", "weight"];
const PREFERENCES: RoutingPreference[] = ["none", "free", "cheapest", "fastest"];
const PREFERENCE_LABELS: Record<RoutingPreference, string> = {
  none: "无偏好",
  free: "优先免费",
  cheapest: "优先最便宜",
  fastest: "优先最快",
};

const MODE_LABELS: Record<RoutingMode, string> = {
  order: "顺序故障转移",
  rotate: "轮转",
  usage: "最少用量",
  smart: "智能重置",
  pace: "配额节奏",
  weight: "加权",
};

export default function RoutingGroupsPage() {
  const [groups, setGroups] = useState<RoutingGroup[] | null>(null);
  const [models, setModels] = useState<ModelDescriptor[]>([]);
  const [name, setName] = useState("");
  const [mode, setMode] = useState<RoutingMode>("order");
  const [purpose, setPurpose] = useState<"chat" | "embedding">("chat");
  const [preference, setPreference] = useState<RoutingPreference>("none");
  const [targets, setTargets] = useState("");
  const [sticky, setSticky] = useState(true);
  const [busyId, setBusyId] = useState<string | null>(null);
  const [creating, setCreating] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    Promise.all([listRoutingGroups(), listControlPlaneModels()])
      .then(([nextGroups, nextModels]) => {
        setGroups(nextGroups);
        setModels(nextModels);
      })
      .catch((reason) => {
        setError(reason instanceof Error ? reason.message : "无法加载路由组");
        setGroups([]);
      });
  }, []);

  const modelPurpose = (model: ModelDescriptor): "chat" | "embedding" =>
    model.purpose ?? (model.protocol === "openai-embedding" ? "embedding" : "chat");
  const suggestions = useMemo(
    () =>
      Array.from(
        new Set(
          models
            .filter((model) => modelPurpose(model) === purpose)
            .map(
              (model) =>
                `${model.provider}/${model.account_name}/${model.model_id}`
            )
        )
      ).slice(0, 8),
    [models, purpose]
  );

  if (groups === null) return <PageSkeleton />;

  const createGroup = async () => {
    const members = parseWeightedRoutingTargets(targets);
    if (!name.trim() || members.length === 0) return;
    setCreating(true);
    setError(null);
    try {
      const created = await createRoutingGroup({
        name: name.trim(),
        mode,
        members,
        sticky,
        preference,
        purpose,
      });
      setGroups((current) => [created, ...(current ?? [])]);
      setName("");
      setTargets("");
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "创建路由组失败");
    } finally {
      setCreating(false);
    }
  };

  const changeMode = async (group: RoutingGroup, nextMode: RoutingMode) => {
    setBusyId(group.id);
    setError(null);
    try {
      const updated = await updateRoutingGroup(group.id, { mode: nextMode });
      setGroups((current) =>
        current?.map((item) => (item.id === group.id ? updated : item)) ?? []
      );
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "更新路由组失败");
    } finally {
      setBusyId(null);
    }
  };

  const changePreference = async (
    group: RoutingGroup,
    next: RoutingPreference
  ) => {
    setBusyId(group.id);
    setError(null);
    try {
      const updated = await updateRoutingGroup(group.id, { preference: next });
      setGroups((current) =>
        current?.map((item) => (item.id === group.id ? updated : item)) ?? []
      );
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "更新路由组失败");
    } finally {
      setBusyId(null);
    }
  };

  const toggleSticky = async (group: RoutingGroup) => {
    setBusyId(group.id);
    try {
      const updated = await updateRoutingGroup(group.id, {
        sticky: !group.sticky,
      });
      setGroups((current) =>
        current?.map((item) => (item.id === group.id ? updated : item)) ?? []
      );
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "更新路由组失败");
    } finally {
      setBusyId(null);
    }
  };

  const removeGroup = async (group: RoutingGroup) => {
    if (!window.confirm(`删除路由组 ${group.name}？`)) return;
    setBusyId(group.id);
    try {
      await deleteRoutingGroup(group.id);
      setGroups((current) =>
        current?.filter((item) => item.id !== group.id) ?? []
      );
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "删除路由组失败");
    } finally {
      setBusyId(null);
    }
  };

  return (
    <section className="p-6">
      <ManagementPageHeader
        description="把多个模型和嵌套路由组合成一个稳定模型 ID。"
      />

      <div className="mb-5 rounded-lg border border-border bg-surface p-4">
        <div className="grid gap-2 md:grid-cols-[1fr_180px_auto]">
          <input
            value={name}
            onChange={(event) => setName(event.target.value)}
            placeholder="路由组名称"
            className="rounded-lg border border-border px-3 py-1.5 text-sm"
          />
          <select
            value={mode}
            onChange={(event) => setMode(event.target.value as RoutingMode)}
            className="rounded-lg border border-border px-3 py-1.5 text-sm"
          >
            {MODES.map((value) => (
              <option key={value} value={value}>
                {MODE_LABELS[value]}
              </option>
            ))}
          </select>
          <label className="flex items-center gap-2 text-sm">
            <input
              type="checkbox"
              checked={sticky}
              onChange={(event) => setSticky(event.target.checked)}
            />
            会话粘性
          </label>
          <select
            value={purpose}
            onChange={(event) => setPurpose(event.target.value as "chat" | "embedding")}
            className="rounded-lg border border-border px-3 py-1.5 text-sm"
            aria-label="路由组用途"
          >
            <option value="chat">对话 Chat</option>
            <option value="embedding">向量 Embedding</option>
          </select>
          <select
            value={preference}
            onChange={(event) => setPreference(event.target.value as RoutingPreference)}
            className="rounded-lg border border-border px-3 py-1.5 text-sm"
            aria-label="候选偏好"
          >
            {PREFERENCES.map((value) => (
              <option key={value} value={value}>
                {PREFERENCE_LABELS[value]}
              </option>
            ))}
          </select>
          <textarea
            value={targets}
            onChange={(event) => setTargets(event.target.value)}
            placeholder={
              "每行一个目标，可写权重：\nopenai/Primary/gpt-5 | 3\ngroup/fast-route @ 2"
            }
            className="min-h-28 rounded-lg border border-border px-3 py-2 font-mono text-xs md:col-span-3"
          />
          <button
            type="button"
            onClick={() => void createGroup()}
            disabled={
              creating ||
              !name.trim() ||
              parseWeightedRoutingTargets(targets).length === 0
            }
            className="rounded-lg bg-text px-3 py-1.5 text-sm text-white disabled:opacity-40 md:col-span-3"
          >
            {creating ? "创建中…" : "创建路由组"}
          </button>
        </div>
        {suggestions.length > 0 && (
          <div className="mt-3 flex flex-wrap gap-1.5">
            {suggestions.map((target) => (
              <button
                key={target}
                type="button"
                onClick={() =>
                  setTargets((current) =>
                    current.trim() ? `${current.trim()}\n${target}` : target
                  )
                }
                className="rounded-full border border-border px-2 py-0.5 font-mono text-[11px] text-text-secondary hover:bg-sidebar"
              >
                {target}
              </button>
            ))}
          </div>
        )}
      </div>

      {error && <p className="mb-3 text-sm text-red-500">{error}</p>}

      {groups.length === 0 ? (
        <EmptyState title="还没有路由组" description="创建一个路由组开始配置多模型选择。" />
      ) : (
        <div className="space-y-2">
          {groups.map((group) => (
            <div key={group.id} className="rounded-lg border border-border bg-surface">
              <div className="flex flex-wrap items-center gap-2 border-b border-border px-4 py-3">
                <LayoutGridIcon className="text-text-secondary" />
                <span className="text-sm font-medium">{group.name}</span>
                <code className="rounded bg-sidebar px-1.5 py-0.5 text-xs text-text-secondary">
                  group/{group.name}
                </code>
                <span className="rounded-full bg-sidebar px-2 py-0.5 text-[10px] text-text-secondary">
                  {group.purpose === "embedding" ? "Embedding" : "Chat"}
                </span>
                <span className="flex-1" />
                <select
                  aria-label="候选偏好"
                  value={group.preference ?? "none"}
                  onChange={(event) =>
                    void changePreference(
                      group,
                      event.target.value as RoutingPreference
                    )
                  }
                  disabled={busyId === group.id}
                  className="rounded-lg border border-border px-2 py-1 text-xs"
                >
                  {PREFERENCES.map((value) => (
                    <option key={value} value={value}>
                      {PREFERENCE_LABELS[value]}
                    </option>
                  ))}
                </select>
                <select
                  value={group.mode}
                  onChange={(event) =>
                    void changeMode(group, event.target.value as RoutingMode)
                  }
                  disabled={busyId === group.id}
                  className="rounded-lg border border-border px-2 py-1 text-xs"
                >
                  {MODES.map((value) => (
                    <option key={value} value={value}>
                      {value}
                    </option>
                  ))}
                </select>
                <button
                  type="button"
                  onClick={() => void toggleSticky(group)}
                  disabled={busyId === group.id}
                  className={`rounded-lg border px-2 py-1 text-xs ${
                    group.sticky
                      ? "border-emerald-500/30 text-emerald-600"
                      : "border-border text-text-secondary"
                  }`}
                >
                  {group.sticky ? "sticky" : "turn"}
                </button>
                <button
                  type="button"
                  onClick={() => void removeGroup(group)}
                  disabled={busyId === group.id}
                  aria-label={`删除路由组 ${group.name}`}
                  className="rounded-lg p-1.5 text-text-secondary hover:bg-sidebar hover:text-red-500"
                >
                  <TrashIcon width={14} height={14} />
                </button>
              </div>
              <div className="space-y-1 px-4 py-3">
                {group.members.map((member, index) => (
                  <div
                    key={`${member.target}-${index}`}
                    className="flex items-center gap-2 text-xs"
                  >
                    <span className="w-5 text-text-secondary">{index + 1}</span>
                    <code className="min-w-0 flex-1 truncate">{member.target}</code>
                    <span className="text-text-secondary">× {member.weight}</span>
                  </div>
                ))}
                <IntentEditor group={group} models={models} onUpdated={(updated) => setGroups((current) => current?.map((item) => item.id === group.id ? updated : item) ?? [])} />
              </div>
            </div>
          ))}
        </div>
      )}
    </section>
  );
}

function IntentEditor({
  group,
  models,
  onUpdated,
}: {
  group: RoutingGroup;
  models: ModelDescriptor[];
  onUpdated: (group: RoutingGroup) => void;
}) {
  const [name, setName] = useState("");
  const [keywords, setKeywords] = useState("");
  const [target, setTarget] = useState(group.members[0]?.target ?? "");
  const [busy, setBusy] = useState(false);

  const add = async () => {
    if (!name.trim() || !keywords.trim() || !target) return;
    setBusy(true);
    try {
      onUpdated(await addRoutingIntent(group.id, { name, keywords, target }));
      setName("");
      setKeywords("");
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="mt-3 border-t border-border pt-3 text-xs">
      <div className="mb-2 flex flex-wrap items-center gap-2">
        <p className="font-medium">意图路由（按关键词提升成员顺序）</p>
        <select
          value={group.intent_model ?? ""}
          onChange={(event) =>
            void updateRoutingGroup(group.id, {
              intent_model: event.target.value || null,
            }).then(onUpdated)
          }
          className="rounded border border-border bg-surface px-2 py-0.5 text-xs"
          aria-label="意图分类器"
        >
          <option value="">仅关键词（不调用模型）</option>
          {models.map((model) => (
            <option key={model.id} value={`${model.provider}/${model.model_id}`}>
              分类器：{model.provider}/{model.model_id}
            </option>
          ))}
        </select>
      </div>
      {group.intents.length === 0 && (
        <p className="mb-1 text-text-secondary">还没有意图规则；未命中时按当前 mode 选择。</p>
      )}
      {group.intents.map((intent) => (
        <div key={intent.id} className="flex items-center gap-2 py-0.5">
          <span className="font-medium">{intent.name}</span>
          <code className="text-text-secondary">{intent.keywords}</code>
          <span className="text-text-secondary">→ {intent.target}</span>
          <button
            type="button"
            aria-label={`删除意图 ${intent.name}`}
            onClick={() => void deleteRoutingIntent(group.id, intent.id).then(onUpdated)}
            className="ml-auto text-text-secondary hover:text-red-500"
          >
            ×
          </button>
        </div>
      ))}
      <div className="mt-2 grid gap-1 sm:grid-cols-[120px_1fr_1fr_auto]">
        <input
          value={name}
          onChange={(event) => setName(event.target.value)}
          placeholder="意图名称"
          className="rounded border border-border px-2 py-1"
        />
        <input
          value={keywords}
          onChange={(event) => setKeywords(event.target.value)}
          placeholder="关键词，逗号分隔"
          className="rounded border border-border px-2 py-1"
        />
        <select
          value={target}
          onChange={(event) => setTarget(event.target.value)}
          className="rounded border border-border bg-surface px-2 py-1"
        >
          {group.members.map((member) => (
            <option key={member.target} value={member.target}>{member.target}</option>
          ))}
        </select>
        <button
          type="button"
          onClick={() => void add()}
          disabled={busy || !name.trim() || !keywords.trim()}
          className="rounded border border-border px-2 py-1 hover:bg-sidebar disabled:opacity-40"
        >
          添加意图
        </button>
      </div>
    </div>
  );
}
