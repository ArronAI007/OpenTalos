"use client";

import Link from "next/link";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";

import {
  AGENTRL_UNSUPPORTED,
  AGENTRL_URL,
  activateAgentRLModelRelease,
  buildAgentRLDataset,
  cancelAgentRLEvaluation,
  cancelAgentRLTrainingJob,
  completeAgentRLCaptureRun,
  createAgentRLEvaluation,
  createAgentRLCaptureRun,
  createAgentRLTrainingJob,
  deleteAgentRLCaptureRun,
  getAgentRLCapabilities,
  listAgentRLCaptureRuns,
  listAgentRLCaptureTraces,
  listAgentRLDatasets,
  listAgentRLEpisodes,
  listAgentRLEvaluations,
  listAgentRLModelReleases,
  listAgentRLTrainingJobs,
  releaseAgentRLEvaluation,
  verifyAgentRLModelRelease,
  type AgentRLBackend,
  type AgentRLCapability,
  type AgentRLCapabilities,
  type AgentRLCaptureRun,
  type AgentRLCaptureTrace,
  type AgentRLDataset,
  type AgentRLEpisode,
  type AgentRLEpisodeStep,
  type AgentRLEvaluation,
  type AgentRLHarness,
  type AgentRLModelRelease,
  type AgentRLReleaseStatus,
  type AgentRLTrainingJob,
} from "@/lib/agentrl-api";
import { EmptyState, ManagementPageHeader } from "@/components/ui/ManagementPage";
import { PageSkeleton } from "@/components/ui/PageSkeleton";
import { copyText } from "@/lib/clipboard";
import { AGENTRL_NAV_ITEMS } from "@/lib/navigation";

type AgentRLSection =
  | "overview"
  | "capture"
  | "datasets"
  | "runs"
  | "evals"
  | "backends";

const SECTION_COPY: Record<
  AgentRLSection,
  { title: string; description: string }
> = {
  overview: {
    title: "AgentRL",
    description:
      "用现有 Harness 采集真实 Agent 轨迹，并将同一份数据交给可替换的训练后端。",
  },
  capture: {
    title: "轨迹接入",
    description:
      "通过 Agent Lightning 或 rLLM 接入真实 Harness，生成可训练的统一 Episode。",
  },
  datasets: {
    title: "数据集与奖励",
    description:
      "将经过 token 对齐和脱敏的 Episode 固化为不可变训练数据集。",
  },
  runs: {
    title: "训练任务",
    description:
      "为数据集选择一个 Harness 和一个训练后端，启动独立、可追踪的训练任务。",
  },
  evals: {
    title: "训练前后评估",
    description:
      "使用同一 Harness 对比训练前后效果，并管理待发布的模型 artifact。",
  },
  backends: {
    title: "运行环境",
    description:
      "检查 Harness 适配器、远程 verl/AReaL Worker 和可用组合。",
  },
};

export function AgentRLWorkspace({ section }: { section: AgentRLSection }) {
  const [capabilities, setCapabilities] = useState<AgentRLCapabilities | null>(
    null
  );
  const [captures, setCaptures] = useState<AgentRLCaptureRun[]>([]);
  const [datasets, setDatasets] = useState<AgentRLDataset[]>([]);
  const [jobs, setJobs] = useState<AgentRLTrainingJob[]>([]);
  const [evaluations, setEvaluations] = useState<AgentRLEvaluation[]>([]);
  const [modelReleases, setModelReleases] = useState<AgentRLModelRelease[]>([]);
  const [episodes, setEpisodes] = useState<AgentRLEpisode[]>([]);
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const pendingImportRef = useRef<string | null>(null);

  const [captureName, setCaptureName] = useState("OpenTalos Harness");
  const [captureSource, setCaptureSource] = useState<AgentRLHarness>("opentalos");
  const [trainingHarness, setTrainingHarness] =
    useState<AgentRLHarness>("agent_lightning");
  const [agentId, setAgentId] = useState("");
  const [upstreamUrl, setUpstreamUrl] = useState("");
  const [datasetId, setDatasetId] = useState("");
  const [captureId, setCaptureId] = useState("");
  const [backend, setBackend] = useState<AgentRLBackend>("verl");
  const [algorithm, setAlgorithm] = useState("grpo");
  const [model, setModel] = useState("Qwen/Qwen3-0.6B");
  const [datasetName, setDatasetName] = useState("OpenTalos Agent Dataset");
  const [evaluationName, setEvaluationName] = useState("训练前后对比");
  const [baselineModel, setBaselineModel] = useState("Qwen/Qwen3-0.6B");
  const [candidateModel, setCandidateModel] = useState("");
  const [autoRegression, setAutoRegression] = useState(true);
  const [minimumDelta, setMinimumDelta] = useState("0");
  const [minimumPassRate, setMinimumPassRate] = useState("0");
  const [maximumRegressions, setMaximumRegressions] = useState("0");

  const refresh = useCallback(async () => {
    const [
      nextCapabilities,
      nextCaptures,
      nextDatasets,
      nextJobs,
      nextEpisodes,
      nextEvaluations,
      nextModelReleases,
    ] =
      await Promise.all([
        getAgentRLCapabilities(),
        listAgentRLCaptureRuns(),
        listAgentRLDatasets(),
        listAgentRLTrainingJobs(),
        listAgentRLEpisodes(),
        listAgentRLEvaluations(),
        listAgentRLModelReleases(),
      ]);
    setCapabilities(nextCapabilities);
    setCaptures(nextCaptures);
    setDatasets(nextDatasets);
    setJobs(nextJobs);
    setEpisodes(nextEpisodes);
    setEvaluations(nextEvaluations);
    setModelReleases(nextModelReleases);
    const firstDataset = nextDatasets[0];
    if (firstDataset) {
      setDatasetId((current) => current || firstDataset.id);
    }
    const pendingId = pendingImportRef.current;
    if (pendingId) {
      const capture = nextCaptures.find((item) => item.id === pendingId);
      if (
        capture &&
        (capture.status === "completed" || capture.status === "failed")
      ) {
        pendingImportRef.current = null;
        if (capture.status === "failed") {
          setError(
            `轨迹导入失败：${capture.error ?? "所选会话无法读取或为空"}`
          );
          setNotice(null);
        } else {
          setError(null);
          setNotice(
            `轨迹导入完成：${capture.name}（${capture.episode_count} 条轨迹）`
          );
        }
      }
    }
  }, []);

  useEffect(() => {
    let active = true;
    queueMicrotask(() => {
      refresh()
        .catch((reason) => {
          if (!active) return;
          setError(
            reason instanceof Error
              ? reason.message
              : "无法连接 AgentRL 控制面"
          );
        })
        .finally(() => {
          if (active) setLoading(false);
        });
    });
    return () => {
      active = false;
    };
  }, [refresh]);

  const running =
    captures.some((capture) => capture.status === "capturing") ||
    jobs.some((job) => job.status === "queued" || job.status === "running") ||
    evaluations.some(
      (evaluation) =>
        evaluation.status === "queued" || evaluation.status === "running"
    );
  useEffect(() => {
    if (!running) return;
    const timer = window.setInterval(() => {
      void refresh().catch(() => undefined);
    }, 3000);
    return () => window.clearInterval(timer);
  }, [refresh, running]);

  const activeCapabilities = capabilities;
  const availableCaptureSources = useMemo(
    () =>
      activeCapabilities?.capture_sources?.filter((item) => item.available) ??
      [],
    [activeCapabilities]
  );
  const availableHarnesses = useMemo(
    () => activeCapabilities?.harnesses.filter((item) => item.available) ?? [],
    [activeCapabilities]
  );
  const availableBackends = useMemo(
    () => activeCapabilities?.backends.filter((item) => item.available) ?? [],
    [activeCapabilities]
  );
  const selectedCaptureSource = availableCaptureSources.some(
    (item) => item.id === captureSource
  )
    ? captureSource
    : ((availableCaptureSources[0]?.id as AgentRLHarness | undefined) ??
      "opentalos");
  const selectedHarness = availableHarnesses.some(
    (item) => item.id === trainingHarness
  )
    ? trainingHarness
    : ((availableHarnesses[0]?.id as AgentRLHarness | undefined) ??
      trainingHarness);
  const selectedBackend = availableBackends.some((item) => item.id === backend)
    ? backend
    : ((availableBackends[0]?.id as AgentRLBackend | undefined) ?? backend);
  const supported = (nextHarness: AgentRLHarness, nextBackend: AgentRLBackend) =>
    activeCapabilities?.supported_pairs.some(
      (item) =>
        item.harness === nextHarness && item.backend === nextBackend
    ) ?? false;

  const runAction = async (action: () => Promise<void>) => {
    setBusy(true);
    setError(null);
    setNotice(null);
    try {
      await action();
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "AgentRL 操作失败");
    } finally {
      setBusy(false);
    }
  };

  const completedCaptures = captures.filter(
    (item) => item.status === "completed" && item.episode_count > 0
  );
  const currentCopy = SECTION_COPY[section];

  if (loading) return <PageSkeleton />;

  return (
    <section className="p-6">
      <ManagementPageHeader
        description={currentCopy.description}
        actions={
          <button
            type="button"
            onClick={() => void runAction(refresh)}
            disabled={busy}
            className="rounded-lg border border-border px-3 py-1.5 text-sm hover:bg-sidebar disabled:opacity-40"
          >
            刷新
          </button>
        }
      />

      <div className="mb-5">
        <h1 className="text-lg font-semibold">{currentCopy.title}</h1>
        <div className="mt-2 flex flex-wrap gap-1.5">
          {AGENTRL_NAV_ITEMS.map((item) => {
            const itemSection =
              item.href.startsWith("/eval")
                ? "evals"
                : item.href === "/agentrl"
                  ? "overview"
                  : item.href.split("/").at(-1);
            return (
              <Link
                key={item.href}
                href={item.href}
                className={`rounded-full border px-2.5 py-1 text-xs ${
                  itemSection === section
                    ? "border-text bg-text text-white"
                    : "border-border text-text-secondary hover:text-text"
                }`}
              >
                {item.label}
              </Link>
            );
          })}
        </div>
      </div>

      {error && (
        <div className="mb-4 rounded-lg border border-red-300 bg-red-50 p-3 text-sm text-red-700">
          {error}
        </div>
      )}
      {notice && (
        <div className="mb-4 rounded-lg border border-emerald-300 bg-emerald-50 p-3 text-sm text-emerald-700">
          {notice}
        </div>
      )}

      {section === "overview" && (
        <Overview
          capabilities={capabilities}
          captures={captures}
          datasets={datasets}
          jobs={jobs}
          episodes={episodes}
        />
      )}

      {section === "capture" && (
        <CapturePanel
          capabilities={capabilities}
          captures={captures}
          episodes={episodes}
          busy={busy}
          harness={selectedCaptureSource}
          onHarness={setCaptureSource}
          name={captureName}
          onName={setCaptureName}
          agentId={agentId}
          onAgentId={setAgentId}
          upstreamUrl={upstreamUrl}
          onUpstreamUrl={setUpstreamUrl}
          onStart={(traceIds) =>
            runAction(async () => {
              const name = captureName.trim();
              const agent = agentId.trim() || null;
              const upstream = upstreamUrl.trim() || null;
              const localSource =
                selectedCaptureSource === "opentalos" ||
                selectedCaptureSource === "external";
              const existingIds = new Set(captures.map((item) => item.id));
              const created = await createAgentRLCaptureRun({
                harness: selectedCaptureSource,
                name,
                agent_id: agent ?? undefined,
                upstream_base_url: upstream ?? undefined,
                trace_ids: localSource ? traceIds : null,
              });
              setCaptures((current) => [
                created,
                ...current.filter((item) => item.id !== created.id),
              ]);
              if (localSource && created.status === "capturing") {
                pendingImportRef.current = created.id;
                setNotice(
                  existingIds.has(created.id)
                    ? `已复用已有采集任务：${created.name}，正在导入轨迹…`
                    : `已创建采集任务：${created.name}，正在导入轨迹…`
                );
              } else {
                setNotice(
                  existingIds.has(created.id)
                    ? `已复用已有采集任务：${created.name}`
                    : `轨迹接入已就绪：${created.name}（${created.episode_count} 条轨迹）`
                );
              }
              if (created.episode_count > 0 || localSource) await refresh();
            })
          }
          onComplete={(id) =>
            runAction(async () => {
              const completed = await completeAgentRLCaptureRun(id);
              setCaptures((current) =>
                current.map((item) => (item.id === id ? completed : item))
              );
            })
          }
          onDelete={(id) =>
            runAction(async () => {
              if (
                !window.confirm(
                  "删除这条采集记录及其轨迹？已生成的数据集不受影响。"
                )
              ) {
                return;
              }
              await deleteAgentRLCaptureRun(id);
              if (pendingImportRef.current === id) {
                pendingImportRef.current = null;
              }
              setCaptures((current) =>
                current.filter((item) => item.id !== id)
              );
              setEpisodes((current) =>
                current.filter((item) => item.capture_run_id !== id)
              );
              setNotice("已删除采集记录");
              await refresh();
            })
          }
        />
      )}

      {section === "datasets" && (
        <DatasetsPanel
          captures={completedCaptures}
          datasets={datasets}
          busy={busy}
          name={datasetName}
          onName={setDatasetName}
          captureId={captureId || completedCaptures[0]?.id || ""}
          onCaptureId={setCaptureId}
          onBuild={(captureId) =>
            runAction(async () => {
              const dataset = await buildAgentRLDataset({
                name: datasetName.trim(),
                capture_run_id: captureId,
              });
              setDatasets((current) => [dataset, ...current]);
              setDatasetId(dataset.id);
              setNotice(`数据集已生成：${dataset.digest.slice(0, 12)}`);
            })
          }
        />
      )}

      {section === "runs" && (
        <RunsPanel
          datasets={datasets}
          jobs={jobs}
          busy={busy}
          datasetId={datasetId}
          onDatasetId={setDatasetId}
          harness={selectedHarness}
          onHarness={setTrainingHarness}
          backend={selectedBackend}
          onBackend={setBackend}
          algorithm={algorithm}
          onAlgorithm={setAlgorithm}
          model={model}
          onModel={setModel}
          autoRegression={autoRegression}
          onAutoRegression={setAutoRegression}
          harnesses={availableHarnesses}
          backends={availableBackends}
          supported={supported}
          onStart={() =>
            runAction(async () => {
              const job = await createAgentRLTrainingJob({
                dataset_id: datasetId,
                harness: selectedHarness,
                backend: selectedBackend,
                algorithm,
                model,
                auto_regression: autoRegression
                  ? {
                      baseline_model: baselineModel.trim(),
                      candidate_model: candidateModel.trim() || undefined,
                      gate: gateValues(
                        minimumDelta,
                        minimumPassRate,
                        maximumRegressions
                      ),
                    }
                  : undefined,
              });
              setJobs((current) => [job, ...current]);
              setNotice(`训练任务已提交：${job.id}`);
            })
          }
          onCancel={(id) =>
            runAction(async () => {
              const job = await cancelAgentRLTrainingJob(id);
              setJobs((current) =>
                current.map((item) => (item.id === id ? job : item))
              );
            })
          }
        />
      )}

      {section === "evals" && (
        <EvaluationPanel
          jobs={jobs}
          evaluations={evaluations}
          releases={modelReleases}
          capabilities={capabilities}
          busy={busy}
          name={evaluationName}
          onName={setEvaluationName}
          baselineModel={baselineModel}
          onBaselineModel={setBaselineModel}
          candidateModel={candidateModel}
          onCandidateModel={setCandidateModel}
          minimumDelta={minimumDelta}
          onMinimumDelta={setMinimumDelta}
          minimumPassRate={minimumPassRate}
          onMinimumPassRate={setMinimumPassRate}
          maximumRegressions={maximumRegressions}
          onMaximumRegressions={setMaximumRegressions}
          onCreate={(jobId) =>
            runAction(async () => {
              const evaluation = await createAgentRLEvaluation({
                name: evaluationName.trim(),
                training_job_id: jobId,
                baseline_model: baselineModel.trim(),
                candidate_model: candidateModel.trim() || undefined,
                gate: gateValues(
                  minimumDelta,
                  minimumPassRate,
                  maximumRegressions
                ),
              });
              setEvaluations((current) => [evaluation, ...current]);
              setNotice(`评估任务已提交：${evaluation.id}`);
            })
          }
          onCancel={(id) =>
            runAction(async () => {
              const evaluation = await cancelAgentRLEvaluation(id);
              setEvaluations((current) =>
                current.map((item) => (item.id === id ? evaluation : item))
              );
            })
          }
          onRelease={(id, status) =>
            runAction(async () => {
              const current = evaluations.find((item) => item.id === id);
              const evaluation = await releaseAgentRLEvaluation({
                id,
                status,
                label:
                  status === "released"
                    ? current?.release_label ||
                      `opentalos-rl-${id.slice(0, 8)}`
                    : current?.release_label || undefined,
              });
              setEvaluations((items) =>
                items.map((item) => (item.id === id ? evaluation : item))
              );
              if (evaluation.model_release) {
                setModelReleases((items) => [
                  evaluation.model_release as AgentRLModelRelease,
                  ...items.filter(
                    (item) => item.label !== evaluation.model_release?.label
                  ),
                ]);
              }
            })
          }
          onActivate={(label) =>
            runAction(async () => {
              const release = await activateAgentRLModelRelease({
                label,
                channel: "production",
              });
              setModelReleases((items) =>
                items.map((item) => ({
                  ...item,
                  active: item.label === release.label,
                }))
              );
            })
          }
          onVerify={(label) =>
            runAction(async () => {
              const result = await verifyAgentRLModelRelease(label);
              setNotice(
                `${label} 签名校验通过：${result.digest.slice(0, 12)}`
              );
            })
          }
        />
      )}

      {section === "backends" && (
        <BackendsPanel
          capabilities={capabilities}
          agentrlUrl={AGENTRL_URL}
          unsupported={AGENTRL_UNSUPPORTED}
        />
      )}
    </section>
  );
}

function Overview({
  capabilities,
  captures,
  datasets,
  jobs,
  episodes,
}: {
  capabilities: AgentRLCapabilities | null;
  captures: AgentRLCaptureRun[];
  datasets: AgentRLDataset[];
  jobs: AgentRLTrainingJob[];
  episodes: AgentRLEpisode[];
}) {
  const running = jobs.filter(
    (job) => job.status === "queued" || job.status === "running"
  ).length;
  const completed = jobs.filter((job) => job.status === "completed").length;
  return (
    <div className="space-y-5">
      <div className="grid gap-2 sm:grid-cols-2 xl:grid-cols-4">
        <Metric label="可用 Harness" value={capabilities?.harnesses.filter((item) => item.available).length ?? 0} />
        <Metric label="轨迹采集" value={captures.length} detail={`${episodes.length} 个 Episode`} />
        <Metric label="数据集" value={datasets.length} />
        <Metric label="训练任务" value={jobs.length} detail={`${running} 运行中 · ${completed} 完成`} />
      </div>
      <div className="grid gap-3 md:grid-cols-2 xl:grid-cols-3">
        {AGENTRL_NAV_ITEMS.slice(1).map((item) => (
          <Link
            key={item.href}
            href={item.href}
            className="rounded-xl border border-border bg-surface p-4 hover:border-text-secondary"
          >
            <p className="text-sm font-medium">{item.label}</p>
            <p className="mt-1 text-xs text-text-secondary">
              {item.href === "/agentrl/capture"
                ? "连接现有 Harness 并采集真实工具调用轨迹。"
                : item.href === "/agentrl/datasets"
                  ? "校验 token/logprob 对齐并生成不可变数据集。"
                  : item.href === "/agentrl/runs"
                    ? "选择 Harness 和 verl/AReaL 后端启动训练。"
                    : item.href.startsWith("/eval")
                      ? "检查训练前后效果和待发布 artifact。"
                      : "查看控制面、远程 Worker 与兼容组合。"}
            </p>
          </Link>
        ))}
      </div>
    </div>
  );
}

function CopyableCode({ value }: { value: string }) {
  const [state, setState] = useState<"idle" | "copied" | "failed">("idle");
  const handleCopy = async () => {
    const ok = await copyText(value);
    setState(ok ? "copied" : "failed");
    window.setTimeout(() => setState("idle"), 1500);
  };
  const label =
    state === "copied" ? "已复制" : state === "failed" ? "复制失败" : "复制";
  return (
    <div className="relative">
      <code className="block break-all rounded-lg bg-sidebar p-2 pr-16">
        {value}
      </code>
      <button
        type="button"
        onClick={() => void handleCopy()}
        className={`absolute right-1.5 top-1.5 rounded border border-border bg-surface px-1.5 py-0.5 text-[10px] hover:bg-sidebar ${
          state === "copied"
            ? "text-emerald-700"
            : state === "failed"
              ? "text-red-600"
              : "text-text-secondary"
        }`}
      >
        {label}
      </button>
    </div>
  );
}

function messageContent(value: unknown): string {
  if (typeof value === "string") return value;
  if (Array.isArray(value)) {
    return value
      .map((item) =>
        typeof item === "string"
          ? item
          : item && typeof item === "object" && "text" in item
            ? String((item as { text?: unknown }).text ?? "")
            : JSON.stringify(item)
      )
      .join("");
  }
  if (value === null || value === undefined) return "";
  return JSON.stringify(value, null, 2);
}

function stepPromptText(step: AgentRLEpisodeStep): string {
  const messages = step.metadata?.request_messages;
  if (Array.isArray(messages) && messages.length > 0) {
    return messages
      .map((message) => {
        if (!message || typeof message !== "object") return String(message);
        const record = message as Record<string, unknown>;
        const role = String(record.role ?? "user");
        return `${role}: ${messageContent(record.content)}`;
      })
      .join("\n\n");
  }
  return "（该步骤未记录输入文本）";
}

function stepOutputText(step: AgentRLEpisodeStep): string {
  const completion = step.metadata?.completion_text;
  if (typeof completion === "string" && completion.trim()) return completion;
  const finish = step.metadata?.finish_reason;
  const tokens = step.completion_token_ids.length;
  return `（该步骤未记录输出文本；completion tokens: ${tokens}${
    finish ? `，finish: ${String(finish)}` : ""
  }）`;
}

function CapturePanel({
  capabilities,
  captures,
  episodes,
  busy,
  harness,
  onHarness,
  name,
  onName,
  agentId,
  onAgentId,
  upstreamUrl,
  onUpstreamUrl,
  onStart,
  onComplete,
  onDelete,
}: {
  capabilities: AgentRLCapabilities | null;
  captures: AgentRLCaptureRun[];
  episodes: AgentRLEpisode[];
  busy: boolean;
  harness: AgentRLHarness;
  onHarness: (value: AgentRLHarness) => void;
  name: string;
  onName: (value: string) => void;
  agentId: string;
  onAgentId: (value: string) => void;
  upstreamUrl: string;
  onUpstreamUrl: (value: string) => void;
  onStart: (traceIds: string[]) => Promise<void>;
  onComplete: (id: string) => Promise<void>;
  onDelete: (id: string) => Promise<void>;
}) {
  const localSource = harness === "opentalos" || harness === "external";
  const [captureTraces, setCaptureTraces] = useState<AgentRLCaptureTrace[]>(
    []
  );
  const [selectedTraceIds, setSelectedTraceIds] = useState<Set<string>>(
    () => new Set()
  );
  const [tracesLoading, setTracesLoading] = useState(false);
  const [tracesError, setTracesError] = useState<string | null>(null);
  const [externalAgentFilter, setExternalAgentFilter] = useState("pi");
  useEffect(() => {
    if (!localSource) return;
    let active = true;
    queueMicrotask(() => {
      setTracesLoading(true);
      setTracesError(null);
      void listAgentRLCaptureTraces(harness)
        .then((list) => {
          if (!active) return;
          setCaptureTraces(list);
          if (harness === "external") {
            const agents = Array.from(
              new Set(list.map((item) => item.source).filter(Boolean))
            );
            const chosen = agents.includes("pi")
              ? "pi"
              : agents[0] ?? "pi";
            setExternalAgentFilter(chosen);
            const visible = list.filter(
              (item) => item.source === chosen
            );
            setSelectedTraceIds(
              new Set(visible.slice(0, 3).map((item) => item.id))
            );
          } else {
            setSelectedTraceIds(
              new Set(list.slice(0, 5).map((item) => item.id))
            );
          }
        })
        .catch((reason) => {
          if (!active) return;
          setCaptureTraces([]);
          setSelectedTraceIds(new Set());
          setTracesError(
            reason instanceof Error ? reason.message : "本地轨迹加载失败"
          );
        })
        .finally(() => {
          if (active) setTracesLoading(false);
        });
    });
    return () => {
      active = false;
    };
  }, [harness, localSource]);
  const externalAgentIds = Array.from(
    new Set(captureTraces.map((item) => item.source).filter(Boolean))
  );
  const externalAgentOptions =
    externalAgentIds.length > 0
      ? externalAgentIds
      : ["pi", "codex", "claude-code", "dsh", "workbuddy"];
  const externalAgentLabel = (agent: string) =>
    ({
      pi: "Pi",
      codex: "Codex",
      "claude-code": "Claude Code",
      dsh: "DSH",
      workbuddy: "WorkBuddy",
    })[agent] ?? agent;
  const visibleTraces =
    harness === "external"
      ? captureTraces.filter((item) => item.source === externalAgentFilter)
      : captureTraces;
  const [selectedCaptureId, setSelectedCaptureId] = useState<string | null>(
    null
  );
  const selectedCapture =
    captures.find((item) => item.id === selectedCaptureId) ??
    captures.find((item) => item.episode_count > 0) ??
    captures[0];
  const selectedId = selectedCapture?.id ?? "";
  const visibleEpisodes = selectedId
    ? episodes.filter(
        (episode) =>
          !episode.capture_run_id || episode.capture_run_id === selectedId
      )
    : episodes;
  const latestManifest = selectedCapture?.manifest ?? {};
  const proxy =
    latestManifest.proxy && typeof latestManifest.proxy === "object"
      ? (latestManifest.proxy as Record<string, unknown>)
      : null;
  return (
    <div className="space-y-5">
      <div className="rounded-xl border border-border bg-surface p-4">
        <h2 className="text-sm font-medium">新建采集任务</h2>
        <div className="mt-3 grid gap-3 md:grid-cols-2">
          <label className="text-sm">
            轨迹来源
            <select
              value={harness}
              onChange={(event) => onHarness(event.target.value as AgentRLHarness)}
              className="mt-1 w-full rounded-lg border border-border bg-surface px-2 py-1.5"
            >
              {(capabilities?.capture_sources ?? []).map((item) => (
                <option key={item.id} value={item.id} disabled={!item.available}>
                  {item.name}{item.available ? "" : "（未接入）"}
                </option>
              ))}
            </select>
          </label>
          <Input label="采集名称" value={name} onChange={onName} />
          {harness !== "opentalos" && harness !== "external" && (
            <>
              <Input
                label="Agent ID（可选）"
                value={agentId}
                onChange={onAgentId}
              />
              <Input
                label="上游模型/Gateway URL（可选）"
                value={upstreamUrl}
                onChange={onUpstreamUrl}
              />
            </>
          )}
        </div>
        {harness === "opentalos" && (
          <p className="mt-3 rounded-lg border border-border bg-sidebar/40 px-3 py-2 text-xs text-text-secondary">
            选择要采集的 OpenTalos 本地任务轨迹（含 user / assistant / tool
            调用记录），无需额外配置代理。
          </p>
        )}
        {harness === "external" && (
          <p className="mt-3 rounded-lg border border-border bg-sidebar/40 px-3 py-2 text-xs text-text-secondary">
            选择要采集的本机外部 Agent（Pi / Codex / Claude Code / DSH /
            WorkBuddy）会话轨迹。
          </p>
        )}
        {localSource && (
          <div className="mt-3 rounded-lg border border-border p-3">
            {harness === "external" && (
              <label className="mb-2 flex items-center gap-2 text-xs">
                外部 Agent
                <select
                  value={externalAgentFilter}
                  onChange={(event) => {
                    const next = event.target.value;
                    setExternalAgentFilter(next);
                    setSelectedTraceIds(
                      new Set(
                        captureTraces
                          .filter((item) => item.source === next)
                          .slice(0, 3)
                          .map((item) => item.id)
                      )
                    );
                  }}
                  className="rounded-lg border border-border bg-surface px-2 py-1 text-text"
                >
                  {externalAgentOptions.map((agent) => (
                    <option key={agent} value={agent}>
                      {externalAgentLabel(agent)}
                    </option>
                  ))}
                </select>
                <span className="text-text-secondary">
                  {visibleTraces.length} 条会话
                </span>
              </label>
            )}
            <div className="flex flex-wrap items-center justify-between gap-2">
              <span className="text-xs font-medium">
                选择要采集的会话轨迹（已选 {selectedTraceIds.size} /{" "}
                {visibleTraces.length}）
              </span>
              <span className="flex items-center gap-1.5">
                <button
                  type="button"
                  disabled={tracesLoading || visibleTraces.length === 0}
                  onClick={() =>
                    setSelectedTraceIds(
                      new Set(visibleTraces.map((item) => item.id))
                    )
                  }
                  className="rounded border border-border px-1.5 py-0.5 text-[10px] text-text-secondary hover:bg-sidebar disabled:opacity-40"
                >
                  全选
                </button>
                <button
                  type="button"
                  disabled={tracesLoading || selectedTraceIds.size === 0}
                  onClick={() => setSelectedTraceIds(new Set())}
                  className="rounded border border-border px-1.5 py-0.5 text-[10px] text-text-secondary hover:bg-sidebar disabled:opacity-40"
                >
                  清空
                </button>
              </span>
            </div>
            {tracesLoading ? (
              <p className="mt-2 text-xs text-text-secondary">加载本地轨迹列表…</p>
            ) : tracesError ? (
              <p className="mt-2 text-xs text-red-600">{tracesError}</p>
            ) : visibleTraces.length === 0 ? (
              <p className="mt-2 text-xs text-text-secondary">
                {harness === "external"
                  ? "该 Agent 暂无本地会话轨迹。"
                  : "没有可用的本地轨迹。"}
              </p>
            ) : (
              <div className="mt-2 max-h-60 space-y-1 overflow-y-auto">
                {visibleTraces.map((trace) => (
                  <label
                    key={trace.id}
                    className="flex cursor-pointer items-start gap-2 rounded-md px-2 py-1.5 text-xs hover:bg-sidebar"
                  >
                    <input
                      type="checkbox"
                      checked={selectedTraceIds.has(trace.id)}
                      onChange={() =>
                        setSelectedTraceIds((current) => {
                          const next = new Set(current);
                          if (next.has(trace.id)) next.delete(trace.id);
                          else next.add(trace.id);
                          return next;
                        })
                      }
                      className="mt-0.5"
                    />
                    <span className="min-w-0 flex-1">
                      <span className="block truncate font-medium">
                        {trace.title}
                      </span>
                      <span className="block truncate text-[11px] text-text-secondary">
                        {trace.subtitle}
                        {trace.updated_at
                          ? ` · ${String(trace.updated_at).replace("T", " ").slice(0, 19)}`
                          : ""}
                      </span>
                    </span>
                  </label>
                ))}
              </div>
            )}
          </div>
        )}
        <button
          type="button"
          disabled={
            busy ||
            !name.trim() ||
            (localSource && (tracesLoading || selectedTraceIds.size === 0))
          }
          onClick={() =>
            void onStart(localSource ? Array.from(selectedTraceIds) : [])
          }
          className="mt-3 rounded-lg bg-text px-3 py-1.5 text-sm text-white disabled:opacity-40"
        >
          创建轨迹接入
        </button>
      </div>

      <div className="rounded-xl border border-border bg-surface p-4">
        <h2 className="text-sm font-medium">采集记录</h2>
        {captures.length === 0 ? (
          <p className="mt-3 text-sm text-text-secondary">还没有采集任务。</p>
        ) : (
          <div className="mt-3 divide-y divide-border">
            {captures.map((item) => (
              <div
                key={item.id}
                className={`flex flex-wrap items-center gap-2 rounded-md px-2 py-3 text-sm ${
                  item.id === selectedId ? "bg-sidebar" : ""
                }`}
              >
                <button
                  type="button"
                  onClick={() => setSelectedCaptureId(item.id)}
                  className="min-w-0 flex-1 truncate text-left font-medium hover:underline"
                >
                  {item.name}
                </button>
                <span className="text-xs text-text-secondary">{item.harness}</span>
                <span
                  className={`rounded px-1.5 py-0.5 text-[10px] ${
                    item.status === "failed"
                      ? "bg-red-500/10 text-red-600"
                      : item.status === "completed"
                        ? "bg-emerald-500/10 text-emerald-700"
                        : "bg-amber-500/15 text-amber-700"
                  }`}
                >
                  {item.status === "capturing"
                    ? "采集中"
                    : item.status === "completed"
                      ? "已完成"
                      : "失败"}
                </span>
                <span className="text-xs text-text-secondary">
                  {item.episode_count} Episode
                </span>
                {item.error && (
                  <span
                    className="max-w-[320px] truncate text-xs text-red-600"
                    title={item.error}
                  >
                    {item.error}
                  </span>
                )}
                {item.status === "capturing" && (
                  <button
                    type="button"
                    disabled={busy}
                    onClick={() => void onComplete(item.id)}
                    className="rounded border border-border px-2 py-1 text-xs"
                  >
                    完成采集
                  </button>
                )}
                <button
                  type="button"
                  disabled={busy}
                  onClick={() => void onDelete(item.id)}
                  className="rounded border border-border px-2 py-1 text-xs text-red-600 hover:bg-sidebar disabled:opacity-40"
                >
                  删除
                </button>
              </div>
            ))}
          </div>
        )}
      </div>

      <div className="rounded-xl border border-border bg-surface p-4">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <h2 className="text-sm font-medium">轨迹明细</h2>
          <span className="text-xs text-text-secondary">
            {selectedCapture
              ? `${selectedCapture.name} · ${visibleEpisodes.length} 条 Episode`
              : `${visibleEpisodes.length} 条 Episode`}
          </span>
        </div>
        {visibleEpisodes.length === 0 ? (
          <p className="mt-3 text-sm text-text-secondary">
            还没有采集到轨迹。选择上方的采集任务，让 Harness 接入后上报的每一条
            Episode 会在这里展示输入、模型输出、工具调用和最终得分。
          </p>
        ) : (
          <div className="mt-3 space-y-2">
            {visibleEpisodes.map((episode, index) => (
              <details
                key={episode.id}
                open={index === 0}
                className="rounded-lg border border-border bg-sidebar/40 p-3 text-xs"
              >
                <summary className="flex cursor-pointer flex-wrap items-center gap-2">
                  <span className="font-medium">{episode.task_id}</span>
                  <span className="rounded bg-sidebar px-1.5 py-0.5 text-[10px] text-text-secondary">
                    {episode.status}
                  </span>
                  <span className="rounded bg-emerald-500/10 px-1.5 py-0.5 text-[10px] text-emerald-700">
                    reward {episode.final_reward}
                  </span>
                  <span className="text-text-secondary">
                    {episode.steps.length} 步
                  </span>
                  {episode.model_id && (
                    <span className="text-text-secondary">{episode.model_id}</span>
                  )}
                  {episode.agent_id && (
                    <span className="text-text-secondary">{episode.agent_id}</span>
                  )}
                </summary>
                <div className="mt-3 space-y-2">
                  {episode.steps.map((step) => (
                    <div
                      key={`${episode.id}:${step.index}`}
                      className="rounded-lg border border-border bg-surface p-3"
                    >
                      <div className="flex flex-wrap items-center gap-2 text-[11px] text-text-secondary">
                        <span className="font-medium text-text">
                          步骤 {step.index + 1}
                        </span>
                        {step.tool_name && (
                          <span className="rounded bg-sidebar px-1.5 py-0.5">
                            工具：{step.tool_name}
                          </span>
                        )}
                        <span>
                          prompt {step.prompt_token_ids.length} tokens · completion{" "}
                          {step.completion_token_ids.length} tokens
                        </span>
                        {step.logprobs.length > 0 && (
                          <span>logprobs {step.logprobs.length}</span>
                        )}
                      </div>
                      <p className="mt-2 text-[11px] font-medium text-text-secondary">
                        输入
                      </p>
                      <pre className="mt-1 max-h-44 overflow-auto whitespace-pre-wrap rounded bg-sidebar p-2 text-[11px]">
                        {stepPromptText(step)}
                      </pre>
                      {step.tool_arguments && (
                        <>
                          <p className="mt-2 text-[11px] font-medium text-text-secondary">
                            工具参数
                          </p>
                          <pre className="mt-1 max-h-36 overflow-auto whitespace-pre-wrap rounded bg-sidebar p-2 text-[11px]">
                            {step.tool_arguments}
                          </pre>
                        </>
                      )}
                      <p className="mt-2 text-[11px] font-medium text-text-secondary">
                        模型输出
                      </p>
                      <pre className="mt-1 max-h-44 overflow-auto whitespace-pre-wrap rounded bg-sidebar p-2 text-[11px]">
                        {stepOutputText(step)}
                      </pre>
                      {step.observation && (
                        <>
                          <p className="mt-2 text-[11px] font-medium text-text-secondary">
                            工具结果 / 观察
                          </p>
                          <pre className="mt-1 max-h-40 overflow-auto whitespace-pre-wrap rounded bg-sidebar p-2 text-[11px]">
                            {step.observation}
                          </pre>
                        </>
                      )}
                    </div>
                  ))}
                </div>
              </details>
            ))}
          </div>
        )}
      </div>

      <details className="rounded-xl border border-border bg-surface p-4">
        <summary className="cursor-pointer text-xs font-medium text-text-secondary">
          高级：Harness 接入信息（可选）
        </summary>
        {selectedCapture ? (
          <div className="mt-3 space-y-2 text-xs">
            <p className="text-text-secondary">Episode 上报地址</p>
            <CopyableCode
              value={String(selectedCapture.manifest.episode_endpoint ?? "未生成")}
            />
            <p className="text-text-secondary">完成采集地址</p>
            <CopyableCode
              value={String(selectedCapture.manifest.complete_endpoint ?? "未生成")}
            />
            {proxy && (
              <>
                <p className="text-text-secondary">Agent Lightning 代理地址</p>
                <CopyableCode
                  value={String(proxy.openai_base_url ?? "未配置代理 URL")}
                />
                <p className="text-text-secondary">启动命令</p>
                <CopyableCode value={String(proxy.start_command ?? "")} />
              </>
            )}
          </div>
        ) : (
          <p className="mt-3 text-sm text-text-secondary">
            创建采集任务后可查看 Harness 接入信息。
          </p>
        )}
      </details>
    </div>
  );
}

function DatasetsPanel({
  captures,
  datasets,
  busy,
  name,
  onName,
  captureId,
  onCaptureId,
  onBuild,
}: {
  captures: AgentRLCaptureRun[];
  datasets: AgentRLDataset[];
  busy: boolean;
  name: string;
  onName: (value: string) => void;
  captureId: string;
  onCaptureId: (value: string) => void;
  onBuild: (captureId: string) => Promise<void>;
}) {
  return (
    <div className="space-y-5">
      <div className="rounded-xl border border-border bg-surface p-4">
        <div className="grid gap-3 md:grid-cols-2">
          <Input label="数据集名称" value={name} onChange={onName} />
          <label className="text-sm">
            已完成的采集任务
            <select
              value={captureId}
              onChange={(event) => onCaptureId(event.target.value)}
              className="mt-1 w-full rounded-lg border border-border bg-surface px-2 py-1.5"
            >
              <option value="">选择采集任务</option>
              {captures.map((item) => (
                <option key={item.id} value={item.id}>
                  {item.name} · {item.episode_count} Episode
                </option>
              ))}
            </select>
          </label>
        </div>
        <button
          type="button"
          disabled={busy || !captureId || !name.trim()}
          onClick={() => void onBuild(captureId)}
          className="mt-3 rounded-lg bg-text px-3 py-1.5 text-sm text-white disabled:opacity-40"
        >
          固化数据集
        </button>
      </div>
      <EntityList
        title="训练数据集"
        empty="还没有固化数据集。"
        rows={datasets.map((dataset) => ({
          id: dataset.id,
          main: dataset.name,
          detail: `${dataset.episode_count} Episode · ${dataset.harness}`,
          meta: dataset.digest.slice(0, 16),
        }))}
      />
    </div>
  );
}

function RunsPanel({
  datasets,
  jobs,
  busy,
  datasetId,
  onDatasetId,
  harness,
  onHarness,
  backend,
  onBackend,
  algorithm,
  onAlgorithm,
  model,
  onModel,
  autoRegression,
  onAutoRegression,
  harnesses,
  backends,
  supported,
  onStart,
  onCancel,
}: {
  datasets: AgentRLDataset[];
  jobs: AgentRLTrainingJob[];
  busy: boolean;
  datasetId: string;
  onDatasetId: (value: string) => void;
  harness: AgentRLHarness;
  onHarness: (value: AgentRLHarness) => void;
  backend: AgentRLBackend;
  onBackend: (value: AgentRLBackend) => void;
  algorithm: string;
  onAlgorithm: (value: string) => void;
  model: string;
  onModel: (value: string) => void;
  autoRegression: boolean;
  onAutoRegression: (value: boolean) => void;
  harnesses: AgentRLCapability[];
  backends: AgentRLCapability[];
  supported: (harness: AgentRLHarness, backend: AgentRLBackend) => boolean;
  onStart: () => Promise<void>;
  onCancel: (id: string) => Promise<void>;
}) {
  return (
    <div className="space-y-5">
      <div className="rounded-xl border border-border bg-surface p-4">
        <h2 className="text-sm font-medium">提交训练任务</h2>
        <div className="mt-3 grid gap-3 md:grid-cols-2 xl:grid-cols-3">
          <label className="text-sm">
            数据集
            <select
              value={datasetId}
              onChange={(event) => onDatasetId(event.target.value)}
              className="mt-1 w-full rounded-lg border border-border bg-surface px-2 py-1.5"
            >
              <option value="">选择数据集</option>
              {datasets.map((item) => (
                <option key={item.id} value={item.id}>{item.name}</option>
              ))}
            </select>
          </label>
          <Select label="Harness" value={harness} options={harnesses} onChange={(value) => onHarness(value as AgentRLHarness)} />
          <Select label="训练后端" value={backend} options={backends} onChange={(value) => onBackend(value as AgentRLBackend)} />
          <Input label="算法" value={algorithm} onChange={onAlgorithm} />
          <Input label="基础模型" value={model} onChange={onModel} />
          <label className="flex items-center gap-2 self-end text-sm">
            <input
              type="checkbox"
              checked={autoRegression}
              onChange={(event) => onAutoRegression(event.target.checked)}
            />
            训练完成后自动回归
          </label>
          <div className="self-end text-xs text-text-secondary">
            {supported(harness, backend)
              ? "当前组合已启用"
              : "当前组合不可用，请检查运行环境。"}
          </div>
        </div>
        <button
          type="button"
          disabled={busy || !datasetId || !supported(harness, backend)}
          onClick={() => void onStart()}
          className="mt-3 rounded-lg bg-text px-3 py-1.5 text-sm text-white disabled:opacity-40"
        >
          启动训练
        </button>
      </div>
      <div className="rounded-xl border border-border bg-surface p-4">
        <h2 className="text-sm font-medium">训练任务</h2>
        {jobs.length === 0 ? (
          <p className="mt-3 text-sm text-text-secondary">还没有训练任务。</p>
        ) : (
          <div className="mt-3 divide-y divide-border">
            {jobs.map((job) => (
              <div key={job.id} className="flex flex-wrap items-center gap-2 py-3 text-sm">
                <span className="min-w-0 flex-1 truncate font-mono text-xs">{job.id}</span>
                <span className="text-xs text-text-secondary">{job.harness} + {job.backend}</span>
                <span className={`text-xs ${job.status === "failed" ? "text-red-600" : "text-text-secondary"}`}>{job.status}</span>
                {(job.status === "queued" || job.status === "running") && (
                  <button type="button" disabled={busy} onClick={() => void onCancel(job.id)} className="rounded border border-border px-2 py-1 text-xs">取消</button>
                )}
              </div>
            ))}
          </div>
        )}
      </div>
    </div>
  );
}

function EvaluationPanel({
  jobs,
  evaluations,
  releases,
  capabilities,
  busy,
  name,
  onName,
  baselineModel,
  onBaselineModel,
  candidateModel,
  onCandidateModel,
  minimumDelta,
  onMinimumDelta,
  minimumPassRate,
  onMinimumPassRate,
  maximumRegressions,
  onMaximumRegressions,
  onCreate,
  onCancel,
  onRelease,
  onActivate,
  onVerify,
}: {
  jobs: AgentRLTrainingJob[];
  evaluations: AgentRLEvaluation[];
  releases: AgentRLModelRelease[];
  capabilities: AgentRLCapabilities | null;
  busy: boolean;
  name: string;
  onName: (value: string) => void;
  baselineModel: string;
  onBaselineModel: (value: string) => void;
  candidateModel: string;
  onCandidateModel: (value: string) => void;
  minimumDelta: string;
  onMinimumDelta: (value: string) => void;
  minimumPassRate: string;
  onMinimumPassRate: (value: string) => void;
  maximumRegressions: string;
  onMaximumRegressions: (value: string) => void;
  onCreate: (jobId: string) => Promise<void>;
  onCancel: (id: string) => Promise<void>;
  onRelease: (id: string, status: AgentRLReleaseStatus) => Promise<void>;
  onActivate: (label: string) => Promise<void>;
  onVerify: (label: string) => Promise<void>;
}) {
  const completed = jobs.filter((job) => job.status === "completed");
  const [selectedJobId, setSelectedJobId] = useState("");
  const selectedJob =
    completed.find((job) => job.id === selectedJobId) ?? completed[0];
  return (
    <div className="space-y-5">
      {!capabilities?.evaluation_worker.available && (
        <div className="rounded-lg border border-amber-300 bg-amber-50 p-3 text-sm text-amber-800">
          评估 Worker 尚未配置。设置 `AGENTRL_EVAL_WORKER_URL` 后可对完成训练的
          Artifact 运行同一 Harness 的训练前后对比。
        </div>
      )}
      {!capabilities?.model_registry.available && (
        <div className="rounded-lg border border-amber-300 bg-amber-50 p-3 text-sm text-amber-800">
          模型仓库尚未就绪：{capabilities?.model_registry.reason}
        </div>
      )}
      <div className="rounded-xl border border-border bg-surface p-4">
        <h2 className="text-sm font-medium">训练前后评估</h2>
        <div className="mt-3 grid gap-3 md:grid-cols-2">
          <label className="text-sm">
            完成训练的任务
            <select
              className="mt-1 w-full rounded-lg border border-border bg-surface px-2 py-1.5"
              value={selectedJob?.id ?? ""}
              onChange={(event) => setSelectedJobId(event.target.value)}
            >
              <option value="">选择训练任务</option>
              {completed.map((job) => (
                <option key={job.id} value={job.id}>
                  {job.id} · {job.algorithm}
                </option>
              ))}
            </select>
          </label>
          <Input label="评估名称" value={name} onChange={onName} />
          <Input
            label="基线模型"
            value={baselineModel}
            onChange={onBaselineModel}
          />
          <Input
            label="候选模型（可选，默认使用训练 Artifact）"
            value={candidateModel}
            onChange={onCandidateModel}
          />
          <Input
            label="最小提升 Δ"
            value={minimumDelta}
            onChange={onMinimumDelta}
          />
          <Input
            label="最低通过率（0-1）"
            value={minimumPassRate}
            onChange={onMinimumPassRate}
          />
          <Input
            label="最大回归案例数"
            value={maximumRegressions}
            onChange={onMaximumRegressions}
          />
        </div>
        <button
          type="button"
          disabled={
            busy ||
            !selectedJob ||
            !name.trim() ||
            !baselineModel.trim() ||
            !capabilities?.evaluation_worker.available
          }
          onClick={() => selectedJob && void onCreate(selectedJob.id)}
          className="mt-3 rounded-lg bg-text px-3 py-1.5 text-sm text-white disabled:opacity-40"
        >
          启动评估
        </button>
      </div>
      <div className="rounded-xl border border-border bg-surface p-4">
        <h2 className="text-sm font-medium">评估与发布记录</h2>
        {evaluations.length === 0 ? (
          <p className="mt-3 text-sm text-text-secondary">
            还没有评估记录。完成训练后可在这里对比基线模型和训练 Artifact。
          </p>
        ) : (
          <div className="mt-3 divide-y divide-border">
            {evaluations.map((evaluation) => {
              const delta =
                typeof evaluation.metrics.delta === "number"
                  ? evaluation.metrics.delta
                  : null;
              return (
                <div key={evaluation.id} className="py-4 text-sm">
                  <div className="flex flex-wrap items-center gap-2">
                    <span className="min-w-0 flex-1 truncate font-medium">
                      {evaluation.name}
                    </span>
                    <span className="text-xs text-text-secondary">
                      {evaluation.baseline_model}
                    </span>
                    <span
                      className={`rounded-full px-2 py-0.5 text-xs ${
                        delta !== null && delta >= 0
                          ? "bg-emerald-500/10 text-emerald-700"
                          : "bg-red-500/10 text-red-700"
                      }`}
                    >
                      {delta === null
                        ? evaluation.status
                        : `Δ ${delta.toFixed(3)}`}
                    </span>
                  </div>
                  <p className="mt-1 text-xs text-text-secondary">
                    {evaluation.status} · {evaluation.cases.length} cases ·
                    发布状态 {evaluation.release_status}
                  </p>
                  {evaluation.status === "completed" && (
                    <div
                      className={`mt-2 rounded-lg px-2 py-1.5 text-xs ${
                        evaluation.gates.passed
                          ? "bg-emerald-500/10 text-emerald-700"
                          : "bg-red-500/10 text-red-700"
                      }`}
                    >
                      回归门禁：{evaluation.gates.passed ? "通过" : "未通过"}
                      {!evaluation.gates.passed &&
                        evaluation.gates.reasons?.length
                        ? ` · ${evaluation.gates.reasons.join("；")}`
                        : ""}
                    </div>
                  )}
                  {evaluation.cases.length > 0 && (
                    <div className="mt-2 grid gap-1 sm:grid-cols-2 xl:grid-cols-3">
                      {evaluation.cases.slice(0, 6).map((item, index) => (
                        <div
                          key={`${evaluation.id}:${index}`}
                          className="rounded-lg bg-sidebar px-2 py-1.5 text-xs"
                        >
                          <span className="font-medium">
                            {String(item.task_id ?? `case ${index + 1}`)}
                          </span>
                          <span className="ml-2 text-text-secondary">
                            {String(item.baseline_reward ?? "-")} →{" "}
                            {String(item.candidate_reward ?? "-")}
                          </span>
                        </div>
                      ))}
                    </div>
                  )}
                  <div className="mt-2 flex flex-wrap gap-1.5">
                    {(evaluation.status === "queued" ||
                      evaluation.status === "running") && (
                      <button
                        type="button"
                        disabled={busy}
                        onClick={() => void onCancel(evaluation.id)}
                        className="rounded border border-border px-2 py-1 text-xs"
                      >
                        取消
                      </button>
                    )}
                    {evaluation.status === "completed" && (
                      <>
                        <button
                          type="button"
                          disabled={busy || !evaluation.gates.passed}
                          onClick={() => void onRelease(evaluation.id, "approved")}
                          className="rounded border border-border px-2 py-1 text-xs"
                        >
                          批准
                        </button>
                        <button
                          type="button"
                          disabled={
                            busy ||
                            !evaluation.gates.passed ||
                            !capabilities?.model_registry.available
                          }
                          onClick={() => void onRelease(evaluation.id, "released")}
                          className="rounded border border-border px-2 py-1 text-xs"
                        >
                          发布
                        </button>
                        <button
                          type="button"
                          disabled={busy}
                          onClick={() => void onRelease(evaluation.id, "rejected")}
                          className="rounded border border-border px-2 py-1 text-xs"
                        >
                          拒绝
                        </button>
                      </>
                    )}
                  </div>
                </div>
              );
            })}
          </div>
        )}
      </div>
      <div className="rounded-xl border border-border bg-surface p-4">
        <h2 className="text-sm font-medium">模型仓库版本</h2>
        {releases.length === 0 ? (
          <p className="mt-3 text-sm text-text-secondary">
            通过回归门禁并发布后，不可变 Artifact 会出现在这里。
          </p>
        ) : (
          <div className="mt-3 divide-y divide-border">
            {releases.map((release) => (
              <div
                key={release.id}
                className="flex flex-wrap items-center gap-2 py-3 text-sm"
              >
                <span className="min-w-0 flex-1 truncate font-medium">
                  {release.label}
                </span>
                <span className="text-xs text-text-secondary">
                  {release.registry} · {release.channel}
                </span>
                <span className="font-mono text-[11px] text-text-secondary">
                  {release.digest.slice(0, 12)}
                </span>
                <span
                  className={`rounded-full px-2 py-0.5 text-xs ${
                    release.active
                      ? "bg-emerald-500/10 text-emerald-700"
                      : "bg-sidebar text-text-secondary"
                  }`}
                >
                  {release.active ? "当前版本" : "历史版本"}
                </span>
                {!release.active && (
                  <button
                    type="button"
                    disabled={busy}
                    onClick={() => void onActivate(release.label)}
                    className="rounded border border-border px-2 py-1 text-xs"
                  >
                    回滚到此版本
                  </button>
                )}
                <button
                  type="button"
                  disabled={busy}
                  onClick={() => void onVerify(release.label)}
                  className="rounded border border-border px-2 py-1 text-xs"
                >
                  校验签名
                </button>
              </div>
            ))}
          </div>
        )}
      </div>
    </div>
  );
}

function BackendsPanel({
  capabilities,
  agentrlUrl,
  unsupported,
}: {
  capabilities: AgentRLCapabilities | null;
  agentrlUrl: string;
  unsupported: boolean;
}) {
  const capabilityItems: Array<{
    id: string;
    name: string;
    available: boolean;
    reason: string | null;
    capabilities: string[];
  }> = [
    ...(capabilities?.harnesses ?? []),
    ...(capabilities?.backends ?? []),
    ...(capabilities?.evaluation_worker
      ? [
          {
            id: "evaluation_worker",
            name: "评估 Worker",
            available: capabilities.evaluation_worker.available,
            reason: capabilities.evaluation_worker.reason,
            capabilities: capabilities.evaluation_worker.capabilities,
          },
        ]
      : []),
    ...(capabilities?.model_registry
      ? [
          {
            id: `registry:${capabilities.model_registry.backend}`,
            name: `模型仓库（${capabilities.model_registry.backend}）`,
            available: capabilities.model_registry.available,
            reason: capabilities.model_registry.reason,
            capabilities: capabilities.model_registry.capabilities,
          },
        ]
      : []),
  ];
  return (
    <div className="space-y-5">
      {unsupported && (
        <div className="rounded-lg border border-amber-300 bg-amber-50 p-3 text-sm text-amber-800">
          AgentRL 控制面依赖安装失败。轻量控制面不需要 torch；请重新运行
          `uv sync --directory agentrl`。
        </div>
      )}
      <div className="rounded-lg border border-border bg-surface p-4 text-sm">
        控制面：<code>{agentrlUrl}</code>
      </div>
      <div className="grid gap-3 md:grid-cols-2">
        {capabilityItems.map((item) => (
          <div key={`${item.id}-${item.name}`} className="rounded-xl border border-border bg-surface p-4">
            <div className="flex items-center justify-between gap-2">
              <p className="font-medium">{item.name}</p>
              <span className={`rounded-full px-2 py-0.5 text-xs ${item.available ? "bg-emerald-500/10 text-emerald-700" : "bg-amber-500/10 text-amber-700"}`}>
                {item.available ? "可用" : "未配置"}
              </span>
            </div>
            <p className="mt-2 text-xs text-text-secondary">{item.reason ?? item.capabilities.join(" · ")}</p>
          </div>
        ))}
      </div>
      <div className="rounded-xl border border-border bg-surface p-4">
        <h2 className="text-sm font-medium">可用组合</h2>
        {capabilities?.supported_pairs.length ? (
          <div className="mt-2 flex flex-wrap gap-2">
            {capabilities.supported_pairs.map((pair) => (
              <span key={`${pair.harness}:${pair.backend}`} className="rounded-full bg-sidebar px-2.5 py-1 text-xs">
                {pair.harness} + {pair.backend}
              </span>
            ))}
          </div>
        ) : (
          <p className="mt-2 text-sm text-text-secondary">
            当前还不存在可用组合。请先配置 `AGENTRL_VERL_WORKER_URL` 或 `AGENTRL_AREAL_WORKER_URL`。
          </p>
        )}
      </div>
    </div>
  );
}

function EntityList({
  title,
  empty,
  rows,
}: {
  title: string;
  empty: string;
  rows: Array<{ id: string; main: string; detail: string; meta: string }>;
}) {
  if (rows.length === 0) return <EmptyState title={title} description={empty} />;
  return (
    <div className="rounded-xl border border-border bg-surface p-4">
      <h2 className="text-sm font-medium">{title}</h2>
      <div className="mt-3 divide-y divide-border">
        {rows.map((row) => (
          <div key={row.id} className="py-3 text-sm">
            <p className="font-medium">{row.main}</p>
            <p className="mt-1 text-xs text-text-secondary">{row.detail}</p>
            <p className="mt-1 truncate font-mono text-[11px] text-text-secondary">{row.meta}</p>
          </div>
        ))}
      </div>
    </div>
  );
}

function gateValues(
  delta: string,
  passRate: string,
  regressions: string
) {
  const parse = (value: string, fallback: number) => {
    const parsed = Number(value);
    return Number.isFinite(parsed) ? parsed : fallback;
  };
  return {
    minimum_delta: parse(delta, 0),
    minimum_pass_rate: Math.max(0, Math.min(1, parse(passRate, 0))),
    maximum_regressions: Math.max(
      0,
      Math.trunc(parse(regressions, 0))
    ),
    minimum_cases: 1,
    allow_simulated: false,
  };
}

function Metric({
  label,
  value,
  detail,
}: {
  label: string;
  value: number;
  detail?: string;
}) {
  return (
    <div className="rounded-xl border border-border bg-surface p-4">
      <p className="text-xs text-text-secondary">{label}</p>
      <p className="mt-1 text-2xl font-semibold">{value}</p>
      {detail && <p className="mt-1 text-xs text-text-secondary">{detail}</p>}
    </div>
  );
}

function Input({
  label,
  value,
  onChange,
}: {
  label: string;
  value: string;
  onChange: (value: string) => void;
}) {
  return (
    <label className="text-sm">
      {label}
      <input
        value={value}
        onChange={(event) => onChange(event.target.value)}
        className="mt-1 w-full rounded-lg border border-border px-2 py-1.5"
      />
    </label>
  );
}

function Select({
  label,
  value,
  options,
  onChange,
}: {
  label: string;
  value: string;
  options: AgentRLCapability[];
  onChange: (value: string) => void;
}) {
  return (
    <label className="text-sm">
      {label}
      <select
        value={value}
        onChange={(event) => onChange(event.target.value)}
        className="mt-1 w-full rounded-lg border border-border bg-surface px-2 py-1.5"
      >
        {options.map((item) => (
          <option key={item.id} value={item.id}>{item.name}</option>
        ))}
      </select>
    </label>
  );
}
