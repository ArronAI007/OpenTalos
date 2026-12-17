"use client";

import { useCallback, useEffect, useMemo, useState } from "react";
import Link from "next/link";

import { ErrorState } from "@/components/ui/ErrorState";
import { PageSkeleton } from "@/components/ui/PageSkeleton";
import {
  createAgentEvalBenchmarkRuns,
  getAgentEvalFailures,
  importAgentEvalOfficialScores,
  importBenchmarkDataset,
  importBenchmarkFile,
  listActiveAgentEvalRuns,
  type AgentEvalBenchmark,
  type AgentEvalFailure,
  type AgentEvalMatrixRow,
  type AgentEvalMatrixTarget,
  type AgentEvalRunSummary,
  type AgentEvalScoreMatrix,
  type AgentEvalTarget,
  type AgentEvalTargetPreset,
} from "@/lib/agenteval-api";
import {
  DEFAULT_LLM_BASE_URLS,
  EMPTY_LLM_DRAFT,
  buildLlmTarget,
  llmBenchmarks,
  llmTargetKey,
  llmTargetSummary,
  llmTargets,
  parseLlmTaskLimit,
  resolveLlmBenchmarkSelection,
  type LlmTargetDraft,
} from "@/lib/agenteval-llm";
import {
  cachedEvalBenchmarks,
  cachedEvalMatrix,
  cachedEvalTargets,
  invalidateEvalCache,
  peekEvalBenchmarks,
  peekEvalMatrix,
  peekEvalTargets,
} from "@/lib/eval-cache";
import { isActiveRun } from "@/lib/eval-runs";
import { matrixTargetsBySource } from "@/lib/eval-matrix";
import { DatasetHelp } from "./dataset-help";
import { EvalTabs } from "./eval-tabs";
import { ScoreMatrix } from "./score-matrix";

const BENCHMARK_STORAGE_KEY = "opentalos.eval.llm.benchmark";
const BENCHMARKS_STORAGE_KEY = "opentalos.eval.llm.benchmarks.v2";
const TARGETS_STORAGE_KEY = "opentalos.eval.llm.targets";
const LIMIT_STORAGE_KEY = "opentalos.eval.llm.limit";
const SAMPLES_STORAGE_KEY = "opentalos.eval.llm.samples";
const PASS_K_STORAGE_KEY = "opentalos.eval.llm.passk";

const NEW_BENCHMARK_DEFAULT_LIMIT = "20";
const POLL_INTERVAL_MS = 2500;

function readStored(key: string): string | null {
  if (typeof window === "undefined") return null;
  try {
    return window.localStorage.getItem(key);
  } catch {
    return null;
  }
}

function writeStored(key: string, value: string): void {
  if (typeof window === "undefined") return;
  try {
    window.localStorage.setItem(key, value);
  } catch {
    // localStorage is optional; a restricted webview keeps selection in memory.
  }
}

function targetKey(target: AgentEvalTarget): string {
  return llmTargetKey(target);
}

function TextField({
  label,
  value,
  placeholder,
  onChange,
}: {
  label: string;
  value: string;
  placeholder?: string;
  onChange: (value: string) => void;
}) {
  return (
    <label className="block text-xs text-text-secondary">
      {label}
      <input
        value={value}
        placeholder={placeholder}
        onChange={(event) => onChange(event.target.value)}
        className="mt-1 w-full rounded-lg border border-border bg-surface px-2 py-1.5 text-sm text-text"
      />
    </label>
  );
}

export function LlmEvaluationCenter() {
  const [benchmarks, setBenchmarks] = useState<AgentEvalBenchmark[] | null>(
    () => {
      const cached = peekEvalBenchmarks();
      return cached ? llmBenchmarks(cached) : null;
    }
  );
  const [targets, setTargets] = useState<AgentEvalTargetPreset[]>(() =>
    llmTargets(peekEvalTargets() ?? [])
  );
  const [customTargets, setCustomTargets] = useState<
    AgentEvalTargetPreset[]
  >([]);
  const [selectedBenchmarkId, setSelectedBenchmarkId] = useState(
    () => readStored(BENCHMARK_STORAGE_KEY) ?? ""
  );
  const [selectedBenchmarkIds, setSelectedBenchmarkIds] = useState<
    Set<string>
  >(() => new Set());
  const [selectionReady, setSelectionReady] = useState(false);
  const [selectedTargetKeys, setSelectedTargetKeys] = useState<Set<string>>(
    () => {
      const stored = readStored(TARGETS_STORAGE_KEY);
      return new Set(stored ? stored.split(",").filter(Boolean) : []);
    }
  );
  const [limitValue, setLimitValue] = useState(
    () => readStored(LIMIT_STORAGE_KEY) ?? NEW_BENCHMARK_DEFAULT_LIMIT
  );
  const [samplesPerTask, setSamplesPerTask] = useState(
    () => readStored(SAMPLES_STORAGE_KEY) ?? "1"
  );
  const [passK, setPassK] = useState(
    () => readStored(PASS_K_STORAGE_KEY) ?? "1"
  );
  const [runs, setRuns] = useState<AgentEvalRunSummary[]>([]);
  const [failureView, setFailureView] = useState<{
    benchmarkName: string;
    targetLabel: string;
    failures: AgentEvalFailure[];
  } | null>(null);
  const [failureLoading, setFailureLoading] = useState(false);
  const [failureError, setFailureError] = useState<string | null>(null);
  const [matrix, setMatrix] = useState<AgentEvalScoreMatrix | null>(() =>
    peekEvalMatrix("llm")
  );
  const [draft, setDraft] = useState<LlmTargetDraft>(EMPTY_LLM_DRAFT);
  const [loading, setLoading] = useState(
    () => peekEvalBenchmarks() === null
  );
  const [publicImportBusy, setPublicImportBusy] = useState(false);
  const [fileImportBusy, setFileImportBusy] = useState(false);
  const [officialImportBusy, setOfficialImportBusy] = useState(false);
  const [runBusy, setRunBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  const loadBenchmarks = useCallback(async (force = false) => {
    const all = await cachedEvalBenchmarks(force);
    const llm = llmBenchmarks(all);
    setBenchmarks(llm);
    return llm;
  }, []);

  const loadMatrix = useCallback(async (force = false) => {
    try {
      setMatrix(await cachedEvalMatrix("llm", force));
    } catch {
      // Supplementary table: keep the previous one on transient errors.
    }
  }, []);

  useEffect(() => {
    let active = true;
    void (async () => {
      try {
        const [allBenchmarks, allTargets, listed] = await Promise.all([
          cachedEvalBenchmarks(),
          cachedEvalTargets(),
          listActiveAgentEvalRuns(),
        ]);
        if (!active) return;
        const llm = llmBenchmarks(allBenchmarks);
        setBenchmarks(llm);
        setTargets(llmTargets(allTargets));
        setRuns(listed);
        const availableIds = llm.map((item) => item.id);
        const stored = readStored(BENCHMARKS_STORAGE_KEY);
        setSelectedBenchmarkIds(
          resolveLlmBenchmarkSelection(stored, availableIds)
        );
        setSelectionReady(true);
        setSelectedBenchmarkId((current) =>
          current && llm.some((item) => item.id === current)
            ? current
            : llm[0]?.id ?? ""
        );
        void loadMatrix();
      } catch (reason) {
        if (active) {
          setError(
            reason instanceof Error ? reason.message : "加载纯大模型评估失败"
          );
        }
      } finally {
        if (active) setLoading(false);
      }
    })();
    return () => {
      active = false;
    };
  }, [loadMatrix]);

  useEffect(() => {
    if (selectedBenchmarkId) {
      writeStored(BENCHMARK_STORAGE_KEY, selectedBenchmarkId);
    }
  }, [selectedBenchmarkId]);

  useEffect(() => {
    if (!selectionReady) return;
    writeStored(
      BENCHMARKS_STORAGE_KEY,
      Array.from(selectedBenchmarkIds).join(",")
    );
  }, [selectedBenchmarkIds, selectionReady]);

  useEffect(() => {
    writeStored(TARGETS_STORAGE_KEY, Array.from(selectedTargetKeys).join(","));
  }, [selectedTargetKeys]);

  useEffect(() => {
    writeStored(LIMIT_STORAGE_KEY, limitValue);
  }, [limitValue]);

  useEffect(() => {
    writeStored(SAMPLES_STORAGE_KEY, samplesPerTask);
  }, [samplesPerTask]);

  useEffect(() => {
    writeStored(PASS_K_STORAGE_KEY, passK);
  }, [passK]);

  // Poll while runs are in flight; when they settle, refresh the score matrix.
  const activeRuns = useMemo(
    () =>
      runs.filter(
        (run) =>
          isActiveRun(run) && run.target?.kind === "llm"
      ),
    [runs]
  );
  const activeCount = activeRuns.length;
  const benchmarkNames = useMemo(
    () => new Map((benchmarks ?? []).map((item) => [item.id, item.name])),
    [benchmarks]
  );
  const activeRunGroups = useMemo(() => {
    const active = new Set<string>();
    const running = new Set<string>();
    let runningCount = 0;
    let queuedCount = 0;
    for (const run of activeRuns) {
      if (run.status === "running") runningCount += 1;
      else queuedCount += 1;
      if (!run.benchmark_id) continue;
      active.add(run.benchmark_id);
      if (run.status === "running") running.add(run.benchmark_id);
    }
    return {
      active: Array.from(active),
      running,
      runningCount,
      queuedCount,
    };
  }, [activeRuns]);

  const hasActiveRuns = activeCount > 0;
  useEffect(() => {
    if (!hasActiveRuns) return;
    let cancelled = false;
    const tick = async () => {
      try {
        const listed = await listActiveAgentEvalRuns();
        if (cancelled) return;
        // Refresh the matrix on every tick: the backend withholds rows that
        // still have active runs, so completed datasets appear only once their
        // evaluation has truly finished.
        invalidateEvalCache({ matrix: true, leaderboards: true });
        await loadMatrix(true);
        if (cancelled) return;
        setRuns(listed);
      } catch {
        // Retry on the next tick.
      }
    };
    const timer = window.setInterval(() => void tick(), POLL_INTERVAL_MS);
    return () => {
      cancelled = true;
      window.clearInterval(timer);
    };
  }, [hasActiveRuns, loadMatrix]);

  const selectedBenchmark =
    benchmarks?.find((item) => item.id === selectedBenchmarkId) ??
    benchmarks?.[0];
  const availableTargets = useMemo(
    () => [...targets, ...customTargets],
    [targets, customTargets]
  );
  const selectedTargets = useMemo(
    () =>
      availableTargets.filter(
        (target) => target.available && selectedTargetKeys.has(targetKey(target))
      ),
    [availableTargets, selectedTargetKeys]
  );
  const checkedBenchmarks = useMemo(
    () =>
      (benchmarks ?? []).filter((item) => selectedBenchmarkIds.has(item.id)),
    [benchmarks, selectedBenchmarkIds]
  );
  const runBenchmarks = useMemo(
    () =>
      checkedBenchmarks.filter(
        (item) => item.installed && item.target_kinds.includes("llm")
      ),
    [checkedBenchmarks]
  );
  const agentOnlyChecked = useMemo(
    () =>
      checkedBenchmarks.filter(
        (item) => item.installed && !item.target_kinds.includes("llm")
      ),
    [checkedBenchmarks]
  );
  const uninstalledChecked = useMemo(
    () => checkedBenchmarks.filter((item) => !item.installed),
    [checkedBenchmarks]
  );
  const evaluatingNames = useMemo(
    () =>
      Array.from(activeRunGroups.running).map(
        (id) => benchmarkNames.get(id) ?? id
      ),
    [activeRunGroups.running, benchmarkNames]
  );
  const pendingEvaluationNames = useMemo(() => {
    const pending = activeRunGroups.active.filter(
      (id) => !activeRunGroups.running.has(id)
    );
    if (runBusy) {
      const activeSet = new Set(activeRunGroups.active);
      for (const item of runBenchmarks) {
        if (!activeSet.has(item.id)) pending.push(item.id);
      }
    }
    return Array.from(new Set(pending)).map(
      (id) => benchmarkNames.get(id) ?? id
    );
  }, [activeRunGroups.active, activeRunGroups.running, benchmarkNames, runBusy, runBenchmarks]);


  const matrixSplit = useMemo(
    () => matrixTargetsBySource(matrix?.targets ?? []),
    [matrix]
  );
  const officialTargets = matrixSplit.official;
  const localTargetsFromApi = useMemo(
    () => matrixSplit.local.filter((target) => target.kind === "llm"),
    [matrixSplit.local]
  );
  // Both the local and official tables use the exact same benchmark rows as
  // the checked benchmark dataset list, so official and self-run scores can be
  // compared row by row.
  const visibleRows = useMemo(() => {
    if (checkedBenchmarks.length === 0) {
      return matrix?.benchmarks ?? [];
    }
    const ids = new Set(checkedBenchmarks.map((item) => item.id));
    return (matrix?.benchmarks ?? []).filter((row) => ids.has(row.id));
  }, [checkedBenchmarks, matrix]);
  const localRows = visibleRows;
  const officialRows = visibleRows;
  const localMatrixTargets = useMemo(() => {
    if (selectedTargets.length > 0) {
      return selectedTargets.map((target) => ({
        key: `llm:${target.target_id}:`,
        label: target.label || target.model || target.target_id,
        detail: llmTargetSummary(target),
        kind: "llm" as const,
        target_id: target.target_id,
      }));
    }
    return localTargetsFromApi;
  }, [localTargetsFromApi, selectedTargets]);

  const installedCount =
    benchmarks?.filter((item) => item.installed).length ?? 0;
  const plannedTaskTotal = runBenchmarks.reduce(
    (sum, benchmark) =>
      sum +
      Math.min(
        parseLlmTaskLimit(limitValue, benchmark.task_count),
        benchmark.task_count
      ),
    0
  );

  const toggleBenchmark = useCallback((benchmarkId: string) => {
    setSelectedBenchmarkIds((current) => {
      const next = new Set(current);
      if (next.has(benchmarkId)) next.delete(benchmarkId);
      else next.add(benchmarkId);
      return next;
    });
  }, []);

  const toggleTarget = useCallback((key: string) => {
    setSelectedTargetKeys((current) => {
      const next = new Set(current);
      if (next.has(key)) next.delete(key);
      else next.add(key);
      return next;
    });
  }, []);

  const handleImport = useCallback(
    async (force = false) => {
      if (!selectedBenchmark) return;
      setPublicImportBusy(true);
      setError(null);
      setNotice(null);
      try {
        const imported = await importBenchmarkDataset(selectedBenchmark.id, {
          force,
        });
        if (imported.skipped) {
          setNotice(
            imported.message ??
              `本地已存在 ${selectedBenchmark.name} 数据集（${imported.task_count} 题），跳过下载`
          );
          return;
        }
        setNotice(
          `已导入 ${selectedBenchmark.name}：${imported.task_count} 个任务`
        );
        invalidateEvalCache({ benchmarks: true });
        await loadBenchmarks();
      } catch (reason) {
        setError(reason instanceof Error ? reason.message : "数据集导入失败");
      } finally {
        setPublicImportBusy(false);
      }
    },
    [loadBenchmarks, selectedBenchmark]
  );

  const handleFileImport = useCallback(
    async (file: File) => {
      if (!selectedBenchmark) return;
      setFileImportBusy(true);
      setError(null);
      setNotice(null);
      try {
        const imported = await importBenchmarkFile(selectedBenchmark.id, file);
        setNotice(
          `已从文件导入 ${selectedBenchmark.name}：${imported.task_count} 个任务`
        );
        invalidateEvalCache({ benchmarks: true });
        await loadBenchmarks();
      } catch (reason) {
        setError(reason instanceof Error ? reason.message : "数据集文件导入失败");
      } finally {
        setFileImportBusy(false);
      }
    },
    [loadBenchmarks, selectedBenchmark]
  );

  const handleRun = useCallback(async () => {
    if (runBenchmarks.length === 0) {
      setError(
        agentOnlyChecked.length > 0 && uninstalledChecked.length === 0
          ? "当前勾选的 Benchmark 仅支持 Agent/官方 harness 执行，不能使用纯大模型目标运行"
          : uninstalledChecked.length > 0
            ? "勾选的 Benchmark 尚未导入数据集，请先在左侧导入数据集（公开数据集或手动导入）后再运行评估"
            : "请至少勾选一个已导入数据的 Benchmark"
      );
      return;
    }
    if (selectedTargets.length === 0) return;
    setRunBusy(true);
    setError(null);
    setNotice(null);
    try {
      const payloadTargets: AgentEvalTarget[] = selectedTargets.map(
        (target) => ({
          kind: target.kind,
          target_id: target.target_id,
          label: target.label,
          provider: target.provider ?? null,
          model: target.model ?? null,
          base_url: target.base_url ?? null,
          api_key_env: target.api_key_env ?? null,
          temperature: target.temperature ?? null,
          max_tokens: target.max_tokens ?? null,
          system_prompt: target.system_prompt ?? null,
          timeout_seconds: target.timeout_seconds ?? null,
        })
      );
      const createdRuns: AgentEvalRunSummary[] = [];
      let taskTotal = 0;
      const requestedSamples = Math.max(
        1,
        Math.min(10, Number.parseInt(samplesPerTask, 10) || 1)
      );
      const requestedK = Math.max(
        1,
        Math.min(requestedSamples, Number.parseInt(passK, 10) || 1)
      );
      for (const benchmark of runBenchmarks) {
        const limit = parseLlmTaskLimit(limitValue, benchmark.task_count);
        const passAtK = benchmark.score_rule === "pass_at_k";
        const created = await createAgentEvalBenchmarkRuns(
          benchmark.id,
          payloadTargets,
          limit,
          passAtK
            ? { samplesPerTask: requestedSamples, passK: requestedK }
            : undefined
        );
        createdRuns.push(...created.runs);
        taskTotal += created.task_count;
        setRuns((current) => [...created.runs, ...current]);
      }
      invalidateEvalCache({ matrix: true, leaderboards: true });
      const skippedParts: string[] = [];
      if (uninstalledChecked.length > 0) {
        skippedParts.push(
          `未导入：${uninstalledChecked.map((item) => item.name).join("、")}`
        );
      }
      if (agentOnlyChecked.length > 0) {
        skippedParts.push(
          `仅 Agent/官方 harness：${agentOnlyChecked
            .map((item) => item.name)
            .join("、")}`
        );
      }
      const skippedNote =
        skippedParts.length > 0 ? `（已跳过 ${skippedParts.join("；")}）` : "";
      setNotice(
        `已提交 ${runBenchmarks.length} 个 Benchmark × ${payloadTargets.length} 个模型 = ${createdRuns.length} 条运行（共 ${taskTotal} 题，均匀抽样）${skippedNote}`
      );
      const listed = await listActiveAgentEvalRuns();
      setRuns(listed);
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "评估启动失败");
    } finally {
      setRunBusy(false);
    }
  }, [
    limitValue,
    passK,
    runBenchmarks,
    samplesPerTask,
    selectedTargets,
    agentOnlyChecked,
    uninstalledChecked,
  ]);

  const handleOfficialScoreImport = useCallback(
    async (file: File) => {
      if (!selectedBenchmark) return;
      setOfficialImportBusy(true);
      setError(null);
      setNotice(null);
      try {
        const parsed = JSON.parse(await file.text()) as unknown;
        if (!parsed || Array.isArray(parsed) || typeof parsed !== "object") {
          throw new Error("官方成绩文件必须是 JSON 对象");
        }
        const record = await importAgentEvalOfficialScores(
          selectedBenchmark.id,
          parsed as Parameters<typeof importAgentEvalOfficialScores>[1]
        );
        invalidateEvalCache({ matrix: true, leaderboards: true });
        await loadMatrix();
        setNotice(
          `已导入官方成绩：${record.target_label || record.target_id} · ${record.score.toFixed(2)} 分（${record.samples} 样本）`
        );
      } catch (reason) {
        setError(reason instanceof Error ? reason.message : "官方成绩导入失败");
      } finally {
        setOfficialImportBusy(false);
      }
    },
    [loadMatrix, selectedBenchmark]
  );

  const openFailureSamples = useCallback(
    async (row: AgentEvalMatrixRow, target: AgentEvalMatrixTarget) => {
      if (target.kind === "official") return;
      setFailureView({
        benchmarkName: row.name,
        targetLabel: target.label,
        failures: [],
      });
      setFailureLoading(true);
      setFailureError(null);
      try {
        const report = await getAgentEvalFailures(row.id, {
          kind: target.kind,
          target_id: target.target_id,
        });
        setFailureView({
          benchmarkName: row.name,
          targetLabel: target.label,
          failures: report.failures,
        });
      } catch (reason) {
        setFailureError(
          reason instanceof Error ? reason.message : "失败样本加载失败"
        );
      } finally {
        setFailureLoading(false);
      }
    },
    []
  );

  const addCustomTarget = useCallback(() => {
    try {
      const target = buildLlmTarget(draft);
      setCustomTargets((current) => [
        ...current.filter((item) => item.target_id !== target.target_id),
        target,
      ]);
      setSelectedTargetKeys((current) =>
        new Set(current).add(targetKey(target))
      );
      setDraft(EMPTY_LLM_DRAFT);
      setError(null);
      setNotice(`已添加模型：${target.label}`);
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "模型配置无效");
    }
  }, [draft]);

  if (loading || !benchmarks) {
    return (
      <div className="p-6">
        <EvalTabs active="llm" />
        <PageSkeleton />
      </div>
    );
  }

  return (
    <section className="space-y-5 p-6">
      <EvalTabs active="llm" />
      <div className="rounded-xl border border-border bg-surface p-4">
        <div className="flex flex-wrap items-end justify-between gap-3">
          <div>
            <h1 className="text-lg font-semibold">纯大模型评估</h1>
            <p className="mt-1 text-sm text-text-secondary">
              选择评估数据集与大模型，实际运行并判分得到自己的评估分数；Benchmark
              官方公开成绩仅作参考。
            </p>
          </div>
          <p className="text-sm text-text-secondary">
            {installedCount} / {benchmarks.length} 个评估集已导入
          </p>
        </div>
      </div>

      {error && <ErrorState message={error} />}
      {notice && (
        <p className="rounded-lg bg-emerald-50 px-3 py-2 text-sm text-emerald-700">
          {notice}
        </p>
      )}

      <div className="grid gap-3 lg:grid-cols-[1.15fr_1fr]">
        <div className="rounded-xl border border-border bg-surface p-4">
          <div className="flex items-center justify-between">
            <h2 className="text-sm font-medium">1. Benchmark 数据集</h2>
            <span className="text-xs text-text-secondary">
              已选 {checkedBenchmarks.length} · 可多选
            </span>
          </div>
          <div className="mt-3 max-h-56 space-y-1 overflow-y-auto rounded-lg border border-border p-1">
            {benchmarks.map((benchmark) => (
              <div
                key={benchmark.id}
                className={`flex items-center gap-2 rounded-md px-2 py-1.5 ${
                  selectedBenchmark?.id === benchmark.id
                    ? "bg-sidebar"
                    : "hover:bg-sidebar/60"
                }`}
              >
                <input
                  type="checkbox"
                  checked={selectedBenchmarkIds.has(benchmark.id)}
                  onChange={() => {
                    const wasChecked = selectedBenchmarkIds.has(benchmark.id);
                    toggleBenchmark(benchmark.id);
                    // Checking a benchmark also makes it the current one for
                    // the import / sampling controls below the list.
                    if (!wasChecked) setSelectedBenchmarkId(benchmark.id);
                  }}
                  aria-label={`选择 ${benchmark.name}`}
                />
                <span className="min-w-0 flex-1">
                  <span className="flex items-center gap-1.5">
                    <button
                      type="button"
                      aria-pressed={selectedBenchmark?.id === benchmark.id}
                      onClick={() => setSelectedBenchmarkId(benchmark.id)}
                      className="min-w-0 truncate text-left text-sm font-medium"
                    >
                      {benchmark.name}
                    </button>
                    <DatasetHelp benchmark={benchmark} />
                  </span>
                  <span className="block truncate text-xs text-text-secondary">
                    {benchmark.category}
                  </span>
                </span>
                <span className="shrink-0 text-xs text-text-secondary">
                  {benchmark.installed
                    ? `${benchmark.task_count} 个任务`
                    : benchmark.remote_dataset
                      ? "待导入"
                      : "需手动导入"}
                </span>
              </div>
            ))}
          </div>
          {selectedBenchmark && (
            <div className="mt-3 space-y-1.5 text-xs">
              <p className="text-text-secondary">
                当前操作数据集：{selectedBenchmark.name}
              </p>
              <div className="flex flex-wrap items-center gap-2">
                <Link
                  href={selectedBenchmark.source_url}
                  target="_blank"
                  rel="noreferrer"
                  className="underline"
                >
                  官方来源
                </Link>
                {selectedBenchmark.remote_dataset ? (
                  <>
                    <button
                      type="button"
                      disabled={publicImportBusy}
                      onClick={() => void handleImport(false)}
                      className="rounded-lg border border-border px-3 py-1.5 disabled:opacity-50"
                    >
                      {publicImportBusy ? "处理中…" : "导入公开数据集"}
                    </button>
                    {selectedBenchmark.installed && (
                      <button
                        type="button"
                        disabled={publicImportBusy}
                        onClick={() => void handleImport(true)}
                        title="忽略本地已有数据，重新从官方源下载并覆盖任务集"
                        className="rounded-lg border border-border px-3 py-1.5 disabled:opacity-50"
                      >
                        重新下载
                      </button>
                    )}
                  </>
                ) : (
                  <span className="text-text-secondary">
                    无公开数据源，请使用“手动导入数据集”或“导入官方成绩”
                  </span>
                )}
                <label
                  className={`cursor-pointer rounded-lg border border-border px-3 py-1.5 ${
                    fileImportBusy ? "opacity-50" : ""
                  }`}
                >
                  手动导入数据集
                  <input
                    type="file"
                    accept=".json,.jsonl,.txt"
                    className="hidden"
                    disabled={fileImportBusy}
                    onChange={(event) => {
                      const file = event.target.files?.[0];
                      event.target.value = "";
                      if (file) void handleFileImport(file);
                    }}
                  />
                </label>
                <label
                  className={`cursor-pointer rounded-lg border border-border px-3 py-1.5 ${
                    officialImportBusy ? "opacity-50" : ""
                  }`}
                  title="导入官方 harness 发布的成绩（JSON：{target_id, tasks:[...]} 或 {target_id, score, samples}）"
                >
                  导入官方成绩 JSON
                  <input
                    type="file"
                    accept=".json,application/json"
                    className="hidden"
                    disabled={officialImportBusy}
                    onChange={(event) => {
                      const file = event.target.files?.[0];
                      event.target.value = "";
                      if (file) void handleOfficialScoreImport(file);
                    }}
                  />
                </label>
                <span className="text-text-secondary">
                  {selectedBenchmark.installed
                    ? `已安装 ${selectedBenchmark.task_count} 个任务`
                    : "尚未导入任务"}
                </span>
              </div>
            </div>
          )}


        </div>

        <div className="rounded-xl border border-border bg-surface p-4">
          <div className="flex items-center justify-between">
            <h2 className="text-sm font-medium">2. 大模型</h2>
            <span className="text-xs text-text-secondary">
              已选 {selectedTargets.length}
            </span>
          </div>
          <div className="mt-3 space-y-2">
            {availableTargets.map((target) => {
              const key = targetKey(target);
              return (
                <label
                  key={key}
                  className={`flex items-center gap-3 rounded-lg border border-border p-3 text-sm ${
                    target.available ? "" : "opacity-55"
                  }`}
                >
                  <input
                    type="checkbox"
                    checked={selectedTargetKeys.has(key)}
                    disabled={!target.available}
                    onChange={() => toggleTarget(key)}
                  />
                  <span className="min-w-0 flex-1">
                    <span className="block font-medium">
                      {target.label || target.model || target.target_id}
                    </span>
                    <span className="block text-xs text-text-secondary">
                      {target.available
                        ? llmTargetSummary(target)
                        : target.reason || "缺少模型或 API Key，配置后可用"}
                    </span>
                  </span>
                </label>
              );
            })}
            {availableTargets.length === 0 && (
              <p className="text-xs text-text-secondary">
                还没有可用的大模型：请在 .env 配置 MODEL_NAME / MODEL_API_KEY，或在下方添加自定义模型。
              </p>
            )}
          </div>
          <details className="mt-3 rounded-lg border border-border p-3">
            <summary className="cursor-pointer text-sm font-medium">
              添加自定义模型
            </summary>
            <div className="mt-3 space-y-2">
              <TextField
                label="模型名"
                value={draft.model}
                onChange={(value) => setDraft({ ...draft, model: value })}
              />
              <TextField
                label="目标 ID（可选）"
                value={draft.targetId}
                onChange={(value) => setDraft({ ...draft, targetId: value })}
              />
              <div className="grid grid-cols-2 gap-2">
                <label className="block text-xs text-text-secondary">
                  接口协议
                  <select
                    value={draft.provider}
                    onChange={(event) =>
                      setDraft({
                        ...draft,
                        provider: event.target
                          .value as LlmTargetDraft["provider"],
                      })
                    }
                    className="mt-1 w-full rounded-lg border border-border bg-surface px-2 py-1.5 text-sm text-text"
                  >
                    <option value="openai-compatible">OpenAI 兼容</option>
                    <option value="anthropic">Anthropic</option>
                  </select>
                </label>
                <TextField
                  label="API Key 环境变量（可选）"
                  value={draft.apiKeyEnv}
                  placeholder="MODEL_API_KEY"
                  onChange={(value) => setDraft({ ...draft, apiKeyEnv: value })}
                />
              </div>
              <TextField
                label="API 地址（可选）"
                value={draft.baseUrl}
                placeholder={DEFAULT_LLM_BASE_URLS[draft.provider]}
                onChange={(value) => setDraft({ ...draft, baseUrl: value })}
              />
              <div className="grid grid-cols-2 gap-2">
                <TextField
                  label="最大输出 Token"
                  value={draft.maxTokens}
                  placeholder="1024"
                  onChange={(value) => setDraft({ ...draft, maxTokens: value })}
                />
                <TextField
                  label="温度"
                  value={draft.temperature}
                  placeholder="0"
                  onChange={(value) =>
                    setDraft({ ...draft, temperature: value })
                  }
                />
              </div>
              <button
                type="button"
                onClick={addCustomTarget}
                className="rounded-lg border border-border px-3 py-1.5 text-xs"
              >
                添加并选中
              </button>
              <p className="text-xs text-text-secondary">
                本机/内网地址默认被拒绝（防止 SSRF）；评测本地服务时请把主机名加入
                AGENTEVAL_LLM_ALLOWED_HOSTS。
              </p>
            </div>
          </details>
          <div className="mt-3 flex flex-wrap items-center gap-2 text-xs text-text-secondary">
            <label className="flex items-center gap-1.5">
              本次评估条数
              <select
                value={limitValue}
                onChange={(event) => setLimitValue(event.target.value)}
                className="rounded-lg border border-border bg-sidebar px-2 py-1 text-text"
              >
                <option value="10">均匀抽样 10 条</option>
                <option value="20">均匀抽样 20 条</option>
                <option value="50">均匀抽样 50 条</option>
                <option value="200">均匀抽样 200 条</option>
                <option value="all">
                  全部 {selectedBenchmark?.task_count ?? 0} 条
                </option>
              </select>
            </label>
            <span>
              将评估 {runBenchmarks.length} 个 Benchmark（共 {plannedTaskTotal}{" "}
              题）× {selectedTargets.length} 个模型 ={" "}
              {plannedTaskTotal * selectedTargets.length} 次
            </span>
          </div>
          {selectedBenchmark?.score_rule === "pass_at_k" && (
            <div className="mt-2 flex flex-wrap items-center gap-3 rounded-lg border border-border bg-sidebar/40 px-3 py-2 text-xs text-text-secondary">
              <span className="font-medium text-text">
                {selectedBenchmark.name} 采样设置
              </span>
              <label className="flex items-center gap-1.5">
                每题采样数 n
                <select
                  value={samplesPerTask}
                  onChange={(event) => {
                    setSamplesPerTask(event.target.value);
                    const nextN = Number.parseInt(event.target.value, 10) || 1;
                    if ((Number.parseInt(passK, 10) || 1) > nextN) {
                      setPassK(String(nextN));
                    }
                  }}
                  className="rounded-lg border border-border bg-surface px-2 py-1 text-text"
                >
                  {[1, 2, 3, 5, 8, 10].map((value) => (
                    <option key={value} value={String(value)}>
                      {value}
                    </option>
                  ))}
                </select>
              </label>
              <label className="flex items-center gap-1.5">
                pass@k
                <select
                  value={Math.min(
                    Number.parseInt(passK, 10) || 1,
                    Number.parseInt(samplesPerTask, 10) || 1
                  )}
                  onChange={(event) => setPassK(event.target.value)}
                  className="rounded-lg border border-border bg-surface px-2 py-1 text-text"
                >
                  {Array.from(
                    {
                      length:
                        Math.max(
                          1,
                          Number.parseInt(samplesPerTask, 10) || 1
                        ),
                    },
                    (_, index) => index + 1
                  ).map((value) => (
                    <option key={value} value={String(value)}>
                      {value}
                    </option>
                  ))}
                </select>
              </label>
              <span>
                每道题独立生成 n 个样本，按无偏 pass@k 估计量聚合（n=1 即 pass@1）。
              </span>
            </div>
          )}
          {uninstalledChecked.length > 0 && (
            <p className="mt-2 rounded-lg border border-amber-200 bg-amber-50 px-3 py-2 text-xs text-amber-800">
              未导入数据集（不会参与运行评估）：
              {uninstalledChecked.map((item) => item.name).join("、")}
              ；请先在左侧导入数据集（公开数据集或手动导入）。
            </p>
          )}
          {agentOnlyChecked.length > 0 && (
            <p className="mt-2 rounded-lg border border-border bg-sidebar/40 px-3 py-2 text-xs text-text-secondary">
              仅支持 Agent/官方 harness（不会参与纯大模型运行评估）：
              {agentOnlyChecked.map((item) => item.name).join("、")}
            </p>
          )}
          <button
            type="button"
            disabled={
              runBusy ||
              activeCount > 0 ||
              runBenchmarks.length === 0 ||
              selectedTargets.length === 0
            }
            onClick={() => void handleRun()}
            className="mt-3 w-full rounded-lg bg-text px-4 py-2 text-sm font-medium text-white disabled:opacity-50"
          >
            {runBusy || activeCount > 0 ? "评估中" : "运行评估"}
          </button>
          <p className="mt-2 text-[11px] leading-relaxed text-text-secondary">
            运行后会实际调用所选大模型作答，并按各 Benchmark
            的判分逻辑（精确匹配、数值/数学等价、pass@k 等）计算你自己的分数；官方公开成绩仅作参考。
          </p>
          {(activeCount > 0 || runBusy) && (
            <div className="mt-3 space-y-1 rounded-lg border border-border bg-sidebar/50 px-3 py-2 text-xs text-text-secondary">
              <p>
                正在评估：
                <span className="font-medium text-text">
                  {evaluatingNames.length > 0
                    ? evaluatingNames.join("、")
                    : "—"}
                </span>
                {activeRunGroups.runningCount > 0
                  ? `（${activeRunGroups.runningCount} 条运行中）`
                  : ""}
              </p>
              <p>
                未评估：
                <span className="font-medium text-text">
                  {pendingEvaluationNames.length > 0
                    ? pendingEvaluationNames.join("、")
                    : "无"}
                </span>
                {activeRunGroups.queuedCount > 0
                  ? `（${activeRunGroups.queuedCount} 条排队）`
                  : ""}
              </p>
              <p>完成后分数矩阵会自动刷新。</p>
            </div>
          )}
        </div>
      </div>

      <div className="rounded-xl border border-border bg-surface p-4">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div>
            <h2 className="text-sm font-medium">3. 评估分数</h2>
            <p className="mt-1 text-xs text-text-secondary">
              行 = Benchmark，列 = 模型；每格为该模型在该 Benchmark
              上的最新结果，分数、样本覆盖、耗时、Token 与失败数统一展示。
            </p>
          </div>
        </div>
        <h3 className="mt-3 text-xs font-medium text-text-secondary">
          我的评估结果（本服务实际运行）
        </h3>
        <p className="mt-0.5 text-[11px] text-text-secondary">
          本服务实际调用所选模型运行并按各 Benchmark 判分逻辑计算：行 = 勾选的
          Benchmark，列 = 勾选的模型；每个模型的新一轮运行会覆盖该
          Benchmark 的历史任务结果，确保各模型对比同一批最新样本。
        </p>
        <ScoreMatrix
          rows={localRows}
          targets={localMatrixTargets}
          selectedBenchmarkId={selectedBenchmarkId}
          onSelectBenchmark={setSelectedBenchmarkId}
          onInspectFailures={(row, target) =>
            void openFailureSamples(row, target)
          }
          emptyTitle="还没有评估结果"
          emptyHint="勾选评估数据集与大模型并点击“运行评估”，这里会生成你自己跑出的分数表。"
        />
        <details className="mt-5 border-t border-border pt-3">
          <summary className="cursor-pointer text-xs font-medium text-text-secondary">
            官方公开成绩（仅供参考，非本次评估结果）
          </summary>
          <p className="mt-1 text-[11px] text-text-secondary">
            Benchmark 方公开的官方成绩（来自公开榜单 / 官方 harness），仅用于对照参考；可在上方“导入官方成绩
            JSON”补充。
          </p>
          <ScoreMatrix
            rows={officialRows}
            targets={officialTargets}
            selectedBenchmarkId={selectedBenchmarkId}
            onSelectBenchmark={setSelectedBenchmarkId}
            emptyTitle="暂无官方成绩"
            emptyHint="当前勾选的 Benchmark 暂无官方公开成绩；在左侧选择对应 Benchmark 并导入官方成绩 JSON 后，会按相同 Benchmark 行对齐显示，便于与本地结果对比。"
          />
        </details>
      </div>
      {failureView && (
        <div className="fixed inset-0 z-50 flex items-center justify-center px-4">
          <div
            className="absolute inset-0 bg-black/50"
            onClick={() => setFailureView(null)}
            aria-hidden="true"
          />
          <div
            role="dialog"
            aria-modal="true"
            aria-label="失败样本"
            className="relative z-10 flex max-h-[85vh] w-full max-w-3xl flex-col rounded-2xl bg-surface p-4 shadow-2xl"
          >
            <div className="flex items-center justify-between gap-3">
              <div>
                <h2 className="text-sm font-semibold">失败样本</h2>
                <p className="mt-0.5 text-xs text-text-secondary">
                  {failureView.benchmarkName} · {failureView.targetLabel}
                </p>
              </div>
              <button
                type="button"
                onClick={() => setFailureView(null)}
                aria-label="关闭"
                className="rounded-lg px-2 py-1 text-sm text-text-secondary hover:bg-sidebar"
              >
                ✕
              </button>
            </div>
            <div className="mt-3 min-h-0 flex-1 space-y-2 overflow-y-auto">
              {failureLoading && (
                <p className="py-6 text-center text-sm text-text-secondary">
                  加载失败样本…
                </p>
              )}
              {failureError && (
                <p className="py-6 text-center text-sm text-red-600">
                  {failureError}
                </p>
              )}
              {!failureLoading &&
                !failureError &&
                failureView.failures.length === 0 && (
                  <p className="py-6 text-center text-sm text-text-secondary">
                    没有失败样本。
                  </p>
                )}
              {failureView.failures.map((failure, index) => (
                <div
                  key={`${failure.task_id}:${index}`}
                  className="rounded-lg border border-border p-3 text-sm"
                >
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <p className="min-w-0 truncate font-medium">
                      {failure.task_name || failure.task_id}
                    </p>
                    <span className="flex shrink-0 items-center gap-1">
                      <span
                        className={`rounded px-1.5 py-0.5 text-[10px] ${
                          failure.kind === "timeout"
                            ? "bg-amber-500/15 text-amber-700"
                            : failure.kind === "error"
                              ? "bg-sidebar text-text-secondary"
                              : "bg-red-500/10 text-red-700"
                        }`}
                      >
                        {failure.kind_label || "失败"}
                      </span>
                      <span className="rounded bg-sidebar px-1.5 py-0.5 text-[10px] text-text-secondary">
                        {failure.status}
                      </span>
                    </span>
                  </div>
                  <p className="mt-1 text-xs text-red-600">{failure.reason}</p>
                  <p className="mt-1 text-[10px] text-text-secondary">
                    耗时{" "}
                    {typeof failure.latency_ms === "number"
                      ? `${(failure.latency_ms / 1000).toFixed(1)}s`
                      : "—"}
                    {failure.timeout_seconds
                      ? ` / 预算 ${failure.timeout_seconds}s`
                      : ""}
                  </p>
                  {failure.error && (
                    <p className="mt-1 break-all font-mono text-[10px] text-text-secondary">
                      {failure.error}
                    </p>
                  )}
                  {failure.prompt && (
                    <div className="mt-2">
                      <p className="text-[11px] font-medium text-text-secondary">
                        样本（题目）
                      </p>
                      <pre className="mt-1 max-h-48 overflow-auto whitespace-pre-wrap rounded bg-sidebar p-2 text-[11px]">
                        {failure.prompt}
                      </pre>
                    </div>
                  )}
                  {failure.expected && (
                    <p className="mt-2 text-xs">
                      <span className="text-text-secondary">预期答案：</span>
                      <span className="font-medium">{failure.expected}</span>
                    </p>
                  )}
                  <div className="mt-2">
                    <p className="text-[11px] font-medium text-text-secondary">
                      {failure.timed_out ? "超时前输出" : "模型回答"}
                    </p>
                    {failure.reply ? (
                      <pre className="mt-1 max-h-56 overflow-auto whitespace-pre-wrap rounded bg-sidebar p-2 text-[11px]">
                        {failure.reply}
                      </pre>
                    ) : (
                      <p className="mt-1 text-xs text-text-secondary">
                        （未返回内容）
                      </p>
                    )}
                  </div>
                </div>
              ))}
            </div>
          </div>
        </div>
      )}
    </section>
  );
}
