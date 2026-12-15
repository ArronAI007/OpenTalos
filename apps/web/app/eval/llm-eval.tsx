"use client";

import {
  Fragment,
  useCallback,
  useEffect,
  useMemo,
  useRef,
  useState,
} from "react";
import Link from "next/link";

import { ErrorState } from "@/components/ui/ErrorState";
import { PageSkeleton } from "@/components/ui/PageSkeleton";
import { TrashIcon } from "@/components/ui/icons";
import {
  createAgentEvalBenchmarkRuns,
  deleteAgentEvalLeaderboardEntry,
  getAgentEvalFailures,
  getAgentEvalLeaderboard,
  getAgentEvalReport,
  getAgentEvalScoreMatrix,
  importBenchmarkDataset,
  importBenchmarkFile,
  importRemoteBenchmark,
  listAgentEvalBenchmarks,
  listAgentEvalRuns,
  listAgentEvalTargets,
  type AgentEvalBenchmark,
  type AgentEvalFailureReport,
  type AgentEvalLeaderboardEntry,
  type AgentEvalReport,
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
  type LlmTargetDraft,
} from "@/lib/agenteval-llm";
import {
  batchSettled,
  isActiveRun,
  mergeActiveRuns,
  sortByRecentRun,
} from "@/lib/eval-runs";
import { EvalTabs } from "./eval-tabs";
import { ScoreMatrix } from "./score-matrix";

const BENCHMARK_STORAGE_KEY = "opentalos.eval.llm.benchmark";
const BENCHMARKS_STORAGE_KEY = "opentalos.eval.llm.benchmarks";
const TARGETS_STORAGE_KEY = "opentalos.eval.llm.targets";
const LIMIT_STORAGE_KEY = "opentalos.eval.llm.limit";

const NEW_BENCHMARK_DEFAULT_LIMIT = "20";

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

function formatTime(value: string | null): string {
  if (!value) return "—";
  const parsed = new Date(value);
  if (Number.isNaN(parsed.getTime())) return value;
  return parsed.toLocaleString();
}

function Metric({
  label,
  value,
  detail,
  good,
}: {
  label: string;
  value: string;
  detail?: string;
  good?: boolean;
}) {
  return (
    <div className="rounded-lg bg-sidebar p-3">
      <p className="text-xs text-text-secondary">{label}</p>
      <p
        className={`mt-1 font-medium ${
          good === undefined ? "" : good ? "text-emerald-700" : "text-red-600"
        }`}
      >
        {value}
      </p>
      {detail && <p className="mt-1 text-xs text-text-secondary">{detail}</p>}
    </div>
  );
}

function LlmReportView({ report }: { report: AgentEvalReport }) {
  const tokens = report.result.usage.total_tokens;
  const passed = report.score.passed;
  return (
    <div className="space-y-4 border-t border-border p-4 text-sm">
      <div className="grid gap-2 sm:grid-cols-2 xl:grid-cols-4">
        <Metric
          label="判分结果"
          value={passed ? "通过" : "失败"}
          good={passed}
          detail={
            report.score.missing.length > 0
              ? `期望答案：${report.score.missing.join("、")}`
              : undefined
          }
        />
        <Metric
          label="耗时"
          value={
            report.result.timed_out
              ? `超时 · ${(report.result.latency_ms / 1000).toFixed(1)}s`
              : `${(report.result.latency_ms / 1000).toFixed(1)}s`
          }
          detail={
            typeof report.manifest.timeout_seconds === "number"
              ? `预算 ${report.manifest.timeout_seconds}s`
              : undefined
          }
          good={report.result.timed_out ? false : undefined}
        />
        <Metric
          label="Token"
          value={typeof tokens === "number" ? String(tokens) : "—"}
          detail={
            typeof report.result.usage.prompt_tokens === "number"
              ? `输入 ${report.result.usage.prompt_tokens} · 输出 ${report.result.usage.completion_tokens}`
              : undefined
          }
        />
        <Metric
          label="模型"
          value={report.manifest.model_name || report.manifest.target_id}
          detail={report.manifest.base_url}
        />
      </div>

      <div className="grid gap-3 lg:grid-cols-2">
        <div className="rounded-lg border border-border p-3">
          <h4 className="font-medium">执行证据</h4>
          <dl className="mt-2 grid grid-cols-[110px_1fr] gap-y-1 text-xs">
            <dt className="text-text-secondary">评估目标</dt>
            <dd>
              {report.manifest.target_label || report.manifest.target_id}
            </dd>
            <dt className="text-text-secondary">Benchmark</dt>
            <dd>{report.manifest.benchmark_id ?? "自定义任务"}</dd>
            <dt className="text-text-secondary">适配器</dt>
            <dd className="font-mono">{report.manifest.adapter}</dd>
            <dt className="text-text-secondary">轮次</dt>
            <dd>{report.manifest.turn_count}</dd>
            <dt className="text-text-secondary">开始时间</dt>
            <dd>{formatTime(report.manifest.started_at)}</dd>
          </dl>
          {report.result.error && (
            <p className="mt-2 rounded bg-red-50 p-2 text-xs text-red-700">
              {report.result.error}
            </p>
          )}
        </div>
        <div className="rounded-lg border border-border p-3">
          <h4 className="font-medium">模型回复</h4>
          <pre className="mt-2 max-h-56 overflow-auto whitespace-pre-wrap rounded bg-sidebar p-2 text-xs">
            {report.result.reply || "无回复"}
          </pre>
        </div>
      </div>
    </div>
  );
}

export function LlmEvaluationCenter() {
  const [benchmarks, setBenchmarks] = useState<AgentEvalBenchmark[] | null>(
    null
  );
  const [targets, setTargets] = useState<AgentEvalTargetPreset[]>([]);
  const [customTargets, setCustomTargets] = useState<
    AgentEvalTargetPreset[]
  >([]);
  const [selectedBenchmarkId, setSelectedBenchmarkId] = useState(
    () => readStored(BENCHMARK_STORAGE_KEY) ?? ""
  );
  const [selectedBenchmarkIds, setSelectedBenchmarkIds] = useState<
    Set<string>
  >(() => {
    const stored = readStored(BENCHMARKS_STORAGE_KEY);
    return new Set(stored ? stored.split(",").filter(Boolean) : []);
  });
  const benchmarkSelectionReady = useRef(false);
  const [selectedTargetKeys, setSelectedTargetKeys] = useState<Set<string>>(
    () => {
      const stored = readStored(TARGETS_STORAGE_KEY);
      return new Set(stored ? stored.split(",").filter(Boolean) : []);
    }
  );
  const [remoteSource, setRemoteSource] = useState<
    "huggingface" | "modelscope"
  >("huggingface");
  const [remoteDataset, setRemoteDataset] = useState("");
  const [remoteName, setRemoteName] = useState("");
  const [remoteSplit, setRemoteSplit] = useState("");
  const [remoteQuestionField, setRemoteQuestionField] = useState("");
  const [remoteAnswerField, setRemoteAnswerField] = useState("");
  const [limitValue, setLimitValue] = useState(
    () => readStored(LIMIT_STORAGE_KEY) ?? NEW_BENCHMARK_DEFAULT_LIMIT
  );
  const [runs, setRuns] = useState<AgentEvalRunSummary[]>([]);
  const [leaderboard, setLeaderboard] = useState<AgentEvalLeaderboardEntry[]>(
    []
  );
  const [matrix, setMatrix] = useState<AgentEvalScoreMatrix | null>(null);
  const [failures, setFailures] = useState<Record<string, AgentEvalFailureReport>>(
    {}
  );
  const [failureTargetKey, setFailureTargetKey] = useState<string | null>(
    null
  );
  const [reports, setReports] = useState<Record<string, AgentEvalReport>>({});
  const [reportRunId, setReportRunId] = useState<string | null>(null);
  const [draft, setDraft] = useState<LlmTargetDraft>(EMPTY_LLM_DRAFT);
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const inFlightIdsRef = useRef<Set<string>>(new Set());

  const loadBenchmarks = useCallback(async () => {
    const all = await listAgentEvalBenchmarks();
    setBenchmarks(llmBenchmarks(all));
  }, []);

  const loadRuns = useCallback(async () => {
    const listed = await listAgentEvalRuns();
    setRuns(listed);
  }, []);

  const loadMatrix = useCallback(async () => {
    try {
      setMatrix(await getAgentEvalScoreMatrix("llm"));
    } catch {
      // The matrix is supplementary: keep the previous one on transient errors.
    }
  }, []);

  const refreshLeaderboard = useCallback(async (benchmarkId: string) => {
    if (!benchmarkId) {
      setLeaderboard([]);
      return;
    }
    const rows = await getAgentEvalLeaderboard(benchmarkId);
    setLeaderboard(sortByRecentRun(rows));
    void loadMatrix();
  }, [loadMatrix]);

  // Runs continue inside the evaluation service while this page is unmounted,
  // so in-flight ids are re-discovered from the server on every poll and a
  // settling batch refreshes the leaderboard + installed counts.
  const syncRuns = useCallback(async () => {
    const listed = await listAgentEvalRuns();
    const inFlight = listed.filter(isActiveRun);
    const settled = batchSettled(inFlightIdsRef.current, inFlight);
    inFlightIdsRef.current = new Set(inFlight.map((run) => run.id));
    setRuns(listed);
    if (settled && selectedBenchmarkId) {
      await refreshLeaderboard(selectedBenchmarkId);
      await loadBenchmarks();
    }
  }, [loadBenchmarks, refreshLeaderboard, selectedBenchmarkId]);


  useEffect(() => {
    let active = true;
    void (async () => {
      try {
        const [allBenchmarks, allTargets, listed] = await Promise.all([
          listAgentEvalBenchmarks(),
          listAgentEvalTargets(),
          listAgentEvalRuns(),
        ]);
        if (!active) return;
        const llm = llmBenchmarks(allBenchmarks);
        setBenchmarks(llm);
        setTargets(llmTargets(allTargets));
        setRuns(listed);
        setSelectedBenchmarkIds((current) => {
          const valid = new Set(llm.map((item) => item.id));
          if (!benchmarkSelectionReady.current) {
            benchmarkSelectionReady.current = true;
            const kept = new Set(
              Array.from(current).filter((id) => valid.has(id))
            );
            // First visit: all LLM benchmarks are checked (multi-select).
            return kept.size > 0 ? kept : new Set(valid);
          }
          return new Set(Array.from(current).filter((id) => valid.has(id)));
        });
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
    if (!selectedBenchmarkId) return;
    writeStored(BENCHMARK_STORAGE_KEY, selectedBenchmarkId);
    let active = true;
    queueMicrotask(() => {
      refreshLeaderboard(selectedBenchmarkId)
        .then(() => {
          if (active) setError(null);
        })
        .catch((reason) => {
          if (active) {
            setError(
              reason instanceof Error ? reason.message : "排行榜加载失败"
            );
          }
        });
    });
    return () => {
      active = false;
    };
  }, [selectedBenchmarkId, refreshLeaderboard]);

  useEffect(() => {
    writeStored(TARGETS_STORAGE_KEY, Array.from(selectedTargetKeys).join(","));
  }, [selectedTargetKeys]);

  useEffect(() => {
    writeStored(
      BENCHMARKS_STORAGE_KEY,
      Array.from(selectedBenchmarkIds).join(",")
    );
  }, [selectedBenchmarkIds]);

  useEffect(() => {
    writeStored(LIMIT_STORAGE_KEY, limitValue);
  }, [limitValue]);

  const selectedBenchmark =
    benchmarks?.find((item) => item.id === selectedBenchmarkId) ??
    benchmarks?.[0];

  const checkedBenchmarks = useMemo(
    () =>
      (benchmarks ?? []).filter((item) => selectedBenchmarkIds.has(item.id)),
    [benchmarks, selectedBenchmarkIds]
  );
  const runBenchmarks = useMemo(() => {
    const installed = checkedBenchmarks.filter((item) => item.installed);
    if (installed.length > 0) return installed;
    return selectedBenchmark?.installed ? [selectedBenchmark] : [];
  }, [checkedBenchmarks, selectedBenchmark]);
  const toggleBenchmark = useCallback((benchmarkId: string) => {
    setSelectedBenchmarkIds((current) => {
      const next = new Set(current);
      if (next.has(benchmarkId)) next.delete(benchmarkId);
      else next.add(benchmarkId);
      return next;
    });
  }, []);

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

  const matrixRows = useMemo(() => {
    if (!matrix) return [];
    if (checkedBenchmarks.length > 0) {
      const ids = new Set(checkedBenchmarks.map((item) => item.id));
      return matrix.benchmarks.filter((row) => ids.has(row.id));
    }
    return matrix.benchmarks.filter(
      (row) =>
        Object.keys(row.cells).length > 0 || row.id === selectedBenchmarkId
    );
  }, [matrix, checkedBenchmarks, selectedBenchmarkId]);

  const matrixTargets = useMemo(() => {
    if (selectedTargets.length > 0) {
      // Chosen models are always columns, even before they have any score.
      return selectedTargets.map((target) => ({
        key: `llm:${target.target_id}:`,
        label: target.label || target.model || target.target_id,
        detail: llmTargetSummary(target),
        kind: "llm" as const,
        target_id: target.target_id,
      }));
    }
    return matrix?.targets ?? [];
  }, [matrix, selectedTargets]);

  const benchmarkRuns = useMemo(
    () =>
      runs.filter(
        (run) =>
          run.benchmark_id === selectedBenchmarkId &&
          run.target?.kind === "llm"
      ),
    [runs, selectedBenchmarkId]
  );

  const activeRuns = useMemo(
    () => benchmarkRuns.filter(isActiveRun),
    [benchmarkRuns]
  );

  const latestRunsByTarget = useMemo(() => {
    const latest = new Map<string, AgentEvalRunSummary>();
    for (const run of benchmarkRuns) {
      if (!run.target || run.status !== "completed") continue;
      const key = targetKey(run.target);
      const existing = latest.get(key);
      if (!existing || run.created_at > existing.created_at) {
        latest.set(key, run);
      }
    }
    return latest;
  }, [benchmarkRuns]);

  const activeRunCount = activeRuns.length;

  useEffect(() => {
    let cancelled = false;
    const tick = () => {
      void syncRuns().catch((reason) => {
        if (!cancelled) {
          setError(
            reason instanceof Error ? reason.message : "运行状态刷新失败"
          );
        }
      });
    };
    tick();
    // Fast while a batch is running, slow while idle so a run started from
    // another tab (or before a navigation) still shows up.
    const timer = window.setInterval(tick, activeRunCount ? 2000 : 15000);
    const onVisibilityChange = () => {
      if (document.visibilityState === "visible") tick();
    };
    document.addEventListener("visibilitychange", onVisibilityChange);
    return () => {
      cancelled = true;
      window.clearInterval(timer);
      document.removeEventListener("visibilitychange", onVisibilityChange);
    };
  }, [activeRunCount, syncRuns]);

  const installedCount =
    benchmarks?.filter((item) => item.installed).length ?? 0;

  const handleImport = useCallback(async () => {
    if (!selectedBenchmark) return;
    setBusy(true);
    setError(null);
    setNotice(null);
    try {
      const imported = await importBenchmarkDataset(selectedBenchmark.id);
      setNotice(
        `已导入 ${selectedBenchmark.name}：${imported.task_count} 个任务`
      );
      await loadBenchmarks();
    } catch (reason) {
      setError(
        reason instanceof Error ? reason.message : "数据集导入失败"
      );
    } finally {
      setBusy(false);
    }
  }, [loadBenchmarks, selectedBenchmark]);

  const handleFileImport = useCallback(
    async (file: File) => {
      if (!selectedBenchmark) return;
      setBusy(true);
      setError(null);
      setNotice(null);
      try {
        const imported = await importBenchmarkFile(selectedBenchmark.id, file);
        setNotice(
          `已从文件导入 ${selectedBenchmark.name}：${imported.task_count} 个任务`
        );
        await loadBenchmarks();
      } catch (reason) {
        setError(reason instanceof Error ? reason.message : "数据集文件导入失败");
      } finally {
        setBusy(false);
      }
    },
    [loadBenchmarks, selectedBenchmark]
  );

  const handleRun = useCallback(async () => {
    if (runBenchmarks.length === 0) {
      setError("请至少选择一个已导入数据的 Benchmark");
      return;
    }
    if (selectedTargets.length === 0) return;
    setBusy(true);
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
      for (const benchmark of runBenchmarks) {
        const limit = parseLlmTaskLimit(limitValue, benchmark.task_count);
        const created = await createAgentEvalBenchmarkRuns(
          benchmark.id,
          payloadTargets,
          limit
        );
        createdRuns.push(...created.runs);
        taskTotal += created.task_count;
      }
      inFlightIdsRef.current = new Set(createdRuns.map((run) => run.id));
      setRuns((current) => mergeActiveRuns(current, createdRuns));
      setNotice(
        `已提交 ${runBenchmarks.length} 个 Benchmark × ${payloadTargets.length} 个模型 = ${createdRuns.length} 条运行（共 ${taskTotal} 题）`
      );
      await loadRuns();
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "评估启动失败");
    } finally {
      setBusy(false);
    }
  }, [
    limitValue,
    loadRuns,
    runBenchmarks,
    selectedTargets,
  ]);

  const handleRemoteImport = useCallback(async () => {
    if (!remoteDataset.trim()) {
      setError("请填写数据集 ID（例如 owner/name）");
      return;
    }
    setBusy(true);
    setError(null);
    setNotice(null);
    try {
      const created = await importRemoteBenchmark({
        source: remoteSource,
        dataset: remoteDataset.trim(),
        name: remoteName.trim() || null,
        split: remoteSplit.trim() || null,
        question_field: remoteQuestionField.trim() || null,
        answer_field: remoteAnswerField.trim() || null,
      });
      await loadBenchmarks();
      setSelectedBenchmarkId(created.benchmark_id);
      setSelectedBenchmarkIds((current) =>
        new Set(current).add(created.benchmark_id)
      );
      setNotice(
        `已从 ${
          remoteSource === "huggingface" ? "HuggingFace" : "ModelScope"
        } 导入 ${created.name}：${created.task_count} 个任务`
      );
      setRemoteDataset("");
      setRemoteName("");
      setRemoteSplit("");
      setRemoteQuestionField("");
      setRemoteAnswerField("");
      await loadMatrix();
    } catch (reason) {
      setError(
        reason instanceof Error ? reason.message : "远程数据集导入失败"
      );
    } finally {
      setBusy(false);
    }
  }, [
    loadBenchmarks,
    loadMatrix,
    remoteAnswerField,
    remoteDataset,
    remoteName,
    remoteQuestionField,
    remoteSource,
    remoteSplit,
  ]);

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

  const toggleTarget = useCallback((key: string) => {
    setSelectedTargetKeys((current) => {
      const next = new Set(current);
      if (next.has(key)) next.delete(key);
      else next.add(key);
      return next;
    });
  }, []);

  const showFailures = useCallback(
    async (entry: AgentEvalLeaderboardEntry) => {
      if (!selectedBenchmark) return;
      const key = targetKey(entry.target);
      if (failureTargetKey === key) {
        setFailureTargetKey(null);
        return;
      }
      setFailureTargetKey(key);
      try {
        const report = await getAgentEvalFailures(
          selectedBenchmark.id,
          entry.target
        );
        setFailures((current) => ({ ...current, [key]: report }));
      } catch (reason) {
        setError(
          reason instanceof Error ? reason.message : "失败明细加载失败"
        );
      }
    },
    [failureTargetKey, selectedBenchmark]
  );

  const toggleReport = useCallback(
    async (run: AgentEvalRunSummary) => {
      if (reportRunId === run.id) {
        setReportRunId(null);
        return;
      }
      setReportRunId(run.id);
      if (reports[run.id]) return;
      try {
        const report = await getAgentEvalReport(run.id);
        setReports((current) => ({ ...current, [run.id]: report }));
      } catch (reason) {
        setError(reason instanceof Error ? reason.message : "报告加载失败");
      }
    },
    [reportRunId, reports]
  );

  const deleteEntry = useCallback(
    async (entry: AgentEvalLeaderboardEntry) => {
      if (!selectedBenchmark) return;
      try {
        await deleteAgentEvalLeaderboardEntry(
          selectedBenchmark.id,
          entry.target
        );
        await refreshLeaderboard(selectedBenchmark.id);
        await loadRuns();
        setNotice("已删除该模型的评估结果");
      } catch (reason) {
        setError(reason instanceof Error ? reason.message : "删除评估结果失败");
      }
    },
    [loadRuns, refreshLeaderboard, selectedBenchmark]
  );

  if (loading || !benchmarks) {
    return (
      <div>
        <div className="px-6 pt-6">
          <EvalTabs active="llm" />
        </div>
        <PageSkeleton />
      </div>
    );
  }

  const plannedTaskTotal = runBenchmarks.reduce(
    (sum, benchmark) =>
      sum +
      Math.min(
        parseLlmTaskLimit(limitValue, benchmark.task_count),
        benchmark.task_count
      ),
    0
  );
  const plannedEvaluations = plannedTaskTotal * selectedTargets.length;

  return (
    <section className="space-y-5 p-6">
      <EvalTabs active="llm" />
      <div className="rounded-xl border border-border bg-surface p-4">
        <div className="flex flex-wrap items-end justify-between gap-3">
          <div>
            <h1 className="text-lg font-semibold">纯大模型评估</h1>
            <p className="mt-1 text-sm text-text-secondary">
              直接调用模型 API 回答 Benchmark 题目，不经过 Agent、工具或工作区。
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

      <div className="grid gap-3 lg:grid-cols-[1.2fr_1fr]">
        <div className="rounded-xl border border-border bg-surface p-4">
          <div className="flex items-center justify-between">
            <h2 className="text-sm font-medium">1. 选择大模型 Benchmark</h2>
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
                  onChange={() => toggleBenchmark(benchmark.id)}
                  aria-label={`选择 ${benchmark.name}`}
                />
                <button
                  type="button"
                  aria-pressed={selectedBenchmark?.id === benchmark.id}
                  onClick={() => setSelectedBenchmarkId(benchmark.id)}
                  className="flex min-w-0 flex-1 items-center gap-3 text-left"
                >
                  <span className="min-w-0 flex-1">
                    <span className="block truncate text-sm font-medium">
                      {benchmark.name}
                    </span>
                    <span className="block truncate text-xs text-text-secondary">
                      {benchmark.category}
                    </span>
                  </span>
                  <span className="shrink-0 text-xs text-text-secondary">
                    {benchmark.installed
                      ? `${benchmark.task_count} 个任务`
                      : "待导入"}
                  </span>
                </button>
              </div>
            ))}
          </div>
          <details className="mt-3 rounded-lg border border-border p-3">
            <summary className="cursor-pointer text-sm font-medium">
              从 HuggingFace / ModelScope 导入数据集为新 Benchmark
            </summary>
            <div className="mt-3 space-y-2">
              <label className="block text-sm">
                数据集来源
                <select
                  value={remoteSource}
                  onChange={(event) =>
                    setRemoteSource(
                      event.target.value as "huggingface" | "modelscope"
                    )
                  }
                  className="mt-1 w-full rounded-lg border border-border bg-surface px-3 py-2"
                >
                  <option value="huggingface">HuggingFace</option>
                  <option value="modelscope">ModelScope</option>
                </select>
              </label>
              <TextField
                label="数据集 ID（owner/name）"
                value={remoteDataset}
                placeholder={
                  remoteSource === "huggingface"
                    ? "例如 openai/gsm8k"
                    : "例如 AI-ModelScope/gsm8k"
                }
                onChange={setRemoteDataset}
              />
              <div className="grid grid-cols-2 gap-2">
                <TextField
                  label="Benchmark 名称（可选）"
                  value={remoteName}
                  onChange={setRemoteName}
                />
                <TextField
                  label="split（可选）"
                  value={remoteSplit}
                  placeholder="test / validation"
                  onChange={setRemoteSplit}
                />
              </div>
              <div className="grid grid-cols-2 gap-2">
                <TextField
                  label="题目字段（可选，自动识别）"
                  value={remoteQuestionField}
                  placeholder="question"
                  onChange={setRemoteQuestionField}
                />
                <TextField
                  label="答案字段（可选，自动识别）"
                  value={remoteAnswerField}
                  placeholder="answer"
                  onChange={setRemoteAnswerField}
                />
              </div>
              <button
                type="button"
                disabled={busy}
                onClick={() => void handleRemoteImport()}
                className="rounded-lg border border-border px-3 py-1.5 text-xs disabled:opacity-50"
              >
                下载并创建 Benchmark
              </button>
              <p className="text-xs text-text-secondary">
                从 HuggingFace / ModelScope 下载公开数据集（parquet / jsonl / json /
                csv），自动识别题目、选项与答案字段并创建纯大模型 Benchmark。
              </p>
            </div>
          </details>
          {selectedBenchmark && (
            <div className="mt-3 space-y-2 text-sm">
              <p className="text-text-secondary">
                {selectedBenchmark.description}
              </p>
              <dl className="grid gap-1 text-xs text-text-secondary">
                <div className="flex gap-2">
                  <dt className="w-16 shrink-0">判分</dt>
                  <dd className="text-text">{selectedBenchmark.scoring}</dd>
                </div>
                <div className="flex gap-2">
                  <dt className="w-16 shrink-0">数据集</dt>
                  <dd className="text-text">
                    {selectedBenchmark.dataset_label ??
                      selectedBenchmark.install_hint}
                  </dd>
                </div>
                {selectedBenchmark.dataset_license && (
                  <div className="flex gap-2">
                    <dt className="w-16 shrink-0">许可</dt>
                    <dd className="text-text">
                      {selectedBenchmark.dataset_license}
                    </dd>
                  </div>
                )}
                <div className="flex gap-2">
                  <dt className="w-16 shrink-0">来源</dt>
                  <dd>
                    <Link
                      href={selectedBenchmark.source_url}
                      target="_blank"
                      rel="noreferrer"
                      className="underline"
                    >
                      {selectedBenchmark.remote_dataset ??
                        selectedBenchmark.source_url}
                    </Link>
                  </dd>
                </div>
              </dl>
              <p className="text-xs text-text-secondary">
                {selectedBenchmark.dataset_note}
              </p>
              <div className="flex flex-wrap items-center gap-2">
                <button
                  type="button"
                  disabled={busy}
                  onClick={() => void handleImport()}
                  className="rounded-lg border border-border px-3 py-1.5 text-xs disabled:opacity-50"
                >
                  {busy ? "处理中…" : "导入公开数据集"}
                </button>
                <label
                  className={`cursor-pointer rounded-lg border border-border px-3 py-1.5 text-xs ${
                    busy ? "opacity-50" : ""
                  }`}
                >
                  手动导入数据集
                  <input
                    type="file"
                    accept=".json,.jsonl,.txt"
                    className="hidden"
                    disabled={busy}
                    onChange={(event) => {
                      const file = event.target.files?.[0];
                      event.target.value = "";
                      if (file) void handleFileImport(file);
                    }}
                  />
                </label>
                <span className="text-xs text-text-secondary">
                  {selectedBenchmark.installed
                    ? `已安装 ${selectedBenchmark.task_count} 个任务`
                    : "尚未导入任务"}
                </span>
              </div>
              <p className="text-xs text-text-secondary">
                下载失败时可手动导入：支持该评估集官方数据行（JSON 数组 / JSONL /
                datasets-server rows 导出）或归一化 EvalTask JSONL。
              </p>
              {selectedBenchmark.installed && (
                <label className="flex items-center gap-2 text-xs text-text-secondary">
                  本次评估条数
                  <select
                    value={limitValue}
                    onChange={(event) => setLimitValue(event.target.value)}
                    className="rounded-lg border border-border bg-sidebar px-2 py-1 text-text"
                  >
                    <option value="10">前 10 条</option>
                    <option value="20">前 20 条</option>
                    <option value="50">前 50 条</option>
                    <option value="200">前 200 条</option>
                    <option value="all">
                      全部 {selectedBenchmark.task_count} 条
                    </option>
                  </select>
                  <span>
                    将评估 {runBenchmarks.length} 个 Benchmark（共 {plannedTaskTotal}{" "}
                    题）× {selectedTargets.length} 个模型 = {plannedEvaluations} 次
                  </span>
                </label>
              )}
            </div>
          )}
        </div>

        <div className="rounded-xl border border-border bg-surface p-4">
          <div className="flex items-center justify-between">
            <h2 className="text-sm font-medium">2. 选择大模型</h2>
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
              <label className="block text-sm">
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
                  className="mt-1 w-full rounded-lg border border-border bg-surface px-3 py-2"
                >
                  <option value="openai-compatible">OpenAI 兼容</option>
                  <option value="anthropic">Anthropic</option>
                </select>
              </label>
              <TextField
                label="API 地址（可选）"
                value={draft.baseUrl}
                placeholder={DEFAULT_LLM_BASE_URLS[draft.provider]}
                onChange={(value) => setDraft({ ...draft, baseUrl: value })}
              />
              <TextField
                label="API Key 环境变量（可选）"
                value={draft.apiKeyEnv}
                placeholder="MODEL_API_KEY"
                onChange={(value) => setDraft({ ...draft, apiKeyEnv: value })}
              />
              <div className="grid grid-cols-2 gap-2">
                <TextField
                  label="最大输出 Token"
                  value={draft.maxTokens}
                  placeholder="1024"
                  onChange={(value) =>
                    setDraft({ ...draft, maxTokens: value })
                  }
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
          <button
            type="button"
            disabled={
              busy ||
              runBenchmarks.length === 0 ||
              selectedTargets.length === 0
            }
            onClick={() => void handleRun()}
            className="mt-3 w-full rounded-lg bg-text px-4 py-2 text-sm font-medium text-white disabled:opacity-50"
          >
            {busy ? "提交中…" : "运行评估"}
          </button>
          {activeRuns.length > 0 && (
            <div className="mt-3 rounded-lg border border-border bg-sidebar/50 p-3">
              <div className="flex items-center justify-between text-xs">
                <span className="font-medium">评估进行中</span>
                <span className="tabular-nums text-text-secondary">
                  {benchmarkRuns.length - activeRuns.length} /{" "}
                  {benchmarkRuns.length}
                </span>
              </div>
              <div className="mt-2 h-1.5 overflow-hidden rounded-full bg-border">
                <div
                  className="h-full rounded-full bg-accent transition-all"
                  style={{
                    width: `${
                      benchmarkRuns.length
                        ? ((benchmarkRuns.length - activeRuns.length) /
                            benchmarkRuns.length) *
                          100
                        : 0
                    }%`,
                  }}
                />
              </div>
              <p className="mt-2 text-xs text-text-secondary">
                正在评估 {activeRuns.length} 条 · 已完成{" "}
                {benchmarkRuns.length - activeRuns.length} 条 · 总计{" "}
                {benchmarkRuns.length} 条
              </p>
            </div>
          )}
        </div>
      </div>

      <div className="rounded-xl border border-border bg-surface p-4">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div>
            <h2 className="text-sm font-medium">3. 大模型排行榜</h2>
            <p className="mt-1 text-xs text-text-secondary">
              所选 Benchmark × 大模型：分数按各 Benchmark 官方计算逻辑折算 ·
              每格为该模型最新结果
            </p>
          </div>
          {selectedBenchmark && (
            <span className="text-xs text-text-secondary">
              {selectedBenchmark.task_count} 个可用任务
            </span>
          )}
        </div>
        <ScoreMatrix
          rows={matrixRows}
          targets={matrixTargets}
          selectedBenchmarkId={selectedBenchmarkId}
          onSelectBenchmark={setSelectedBenchmarkId}
        />
        <div className="mt-5 border-t border-border pt-3">
          <h3 className="text-xs font-medium text-text-secondary">
            所选 Benchmark 明细：{selectedBenchmark?.name ?? "—"}
          </h3>
        </div>
        {leaderboard.length === 0 ? (
          <p className="mt-4 text-sm text-text-secondary">
            尚无排行榜成绩。导入任务并运行至少一个大模型后会显示排名。
          </p>
        ) : (
          <div className="mt-3 overflow-x-auto">
            <table className="w-full min-w-[900px] text-left text-sm">
              <thead className="border-b border-border text-xs text-text-secondary">
                <tr>
                  <th className="py-2 pr-2">排名</th>
                  <th className="py-2 pr-3">模型</th>
                  <th
                    className="py-2 pr-3"
                    title="与业界排行榜一致：按该 Benchmark 的官方指标给出 0-100 分"
                  >
                    分数
                    <span className="ml-1 font-normal">
                      ({selectedBenchmark?.metric ?? "Acc"}, %)
                    </span>
                  </th>
                  <th className="py-2 pr-3">样本数</th>
                  <th className="py-2 pr-3">超时 / 错误</th>
                  <th className="py-2 pr-3">平均耗时</th>
                  <th className="py-2 pr-3">Token</th>
                  <th className="py-2 pr-3">最近运行 ↓</th>
                  <th className="py-2 pr-1 text-right">操作</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-border">
                {leaderboard.map((entry) => {
                  const key = targetKey(entry.target);
                  const latest = latestRunsByTarget.get(key);
                  return (
                    <Fragment key={key}>
                      <tr>
                        <td className="py-3 pr-2 font-mono">#{entry.rank}</td>
                        <td className="py-3 pr-3">
                          <p className="flex flex-wrap items-center gap-1.5 font-medium">
                            {entry.target.label || entry.target.model || entry.target.target_id}
                            {entry.source === "official" && (
                              <span className="rounded bg-indigo-500/10 px-1.5 py-0.5 text-[10px] font-normal text-indigo-700">
                                官方
                              </span>
                            )}
                          </p>
                          <p className="text-xs text-text-secondary">
                            {llmTargetSummary(entry.target)}
                          </p>
                        </td>
                        <td className="py-3 pr-3">
                          {typeof entry.score === "number" ? (
                            <>
                              <p className="text-base font-semibold tabular-nums">
                                {entry.score.toFixed(2)}
                              </p>
                              {entry.passed !== null &&
                              entry.failed !== null ? (
                                <p className="text-[10px] text-text-secondary">
                                  通过 {entry.passed} · 失败 {entry.failed}
                                </p>
                              ) : (
                                <p className="text-[10px] text-text-secondary">
                                  官方成绩 · {entry.scored} 样本
                                </p>
                              )}
                            </>
                          ) : (
                            <span
                              className="text-text-secondary"
                              title="没有可评分的运行结果"
                            >
                              —
                            </span>
                          )}
                        </td>
                        <td className="py-3 pr-3 tabular-nums">{entry.scored}</td>
                        <td className="py-3 pr-3 tabular-nums text-xs">
                          {entry.timeouts} / {entry.errors}
                        </td>
                        <td className="py-3 pr-3 tabular-nums">
                          {typeof entry.avg_latency_ms === "number"
                            ? `${(entry.avg_latency_ms / 1000).toFixed(1)}s`
                            : "—"}
                        </td>
                        <td className="py-3 pr-3 tabular-nums">
                          {typeof entry.total_tokens === "number"
                            ? entry.total_tokens
                            : "—"}
                        </td>
                        <td className="py-3 pr-3 text-xs text-text-secondary">
                          {formatTime(entry.last_run_at)}
                        </td>
                        <td className="py-3 pr-1 text-right">
                          <div className="flex items-center justify-end gap-2 text-xs">
                            <button
                              type="button"
                              onClick={() => void showFailures(entry)}
                              className="rounded border border-border px-2 py-1"
                            >
                              失败明细
                            </button>
                            <button
                              type="button"
                              disabled={!latest}
                              onClick={() => latest && void toggleReport(latest)}
                              className="rounded border border-border px-2 py-1 disabled:opacity-40"
                            >
                              查看报告
                            </button>
                            <button
                              type="button"
                              aria-label="删除结果"
                              onClick={() => void deleteEntry(entry)}
                              className="rounded border border-border p-1 text-red-600"
                            >
                              <TrashIcon className="h-3.5 w-3.5" />
                            </button>
                          </div>
                        </td>
                      </tr>
                      {failureTargetKey === key && (
                        <tr>
                          <td colSpan={9} className="bg-sidebar/40 p-3">
                            <FailureList report={failures[key]} />
                          </td>
                        </tr>
                      )}
                      {reportRunId && latest && reportRunId === latest.id && (
                        <tr>
                          <td colSpan={9}>
                            {reports[latest.id] ? (
                              <LlmReportView report={reports[latest.id]} />
                            ) : (
                              <p className="p-3 text-xs text-text-secondary">
                                正在加载报告…
                              </p>
                            )}
                          </td>
                        </tr>
                      )}
                    </Fragment>
                  );
                })}
              </tbody>
            </table>
          </div>
        )}
      </div>
    </section>
  );
}

function FailureList({
  report,
}: {
  report: AgentEvalFailureReport | undefined;
}) {
  if (!report) {
    return <p className="text-xs text-text-secondary">正在加载失败明细…</p>;
  }
  if (report.failures.length === 0) {
    return <p className="text-xs text-text-secondary">该模型没有失败样本。</p>;
  }
  return (
    <div className="space-y-2">
      <p className="text-xs text-text-secondary">
        失败 {report.summary.total} 条 · 超时 {report.summary.timeouts} · 答错{" "}
        {report.summary.incorrect} · 错误 {report.summary.errors}
      </p>
      <div className="max-h-64 overflow-auto rounded border border-border bg-surface">
        <table className="w-full text-left text-xs">
          <thead className="border-b border-border text-text-secondary">
            <tr>
              <th className="px-2 py-1.5">任务</th>
              <th className="px-2 py-1.5">类别</th>
              <th className="px-2 py-1.5">原因</th>
              <th className="px-2 py-1.5">模型回复</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-border">
            {report.failures.map((failure) => (
              <tr key={failure.task_id}>
                <td className="max-w-[220px] px-2 py-1.5">
                  <span className="block truncate">{failure.task_name}</span>
                  <span className="block truncate text-text-secondary">
                    {failure.task_id}
                  </span>
                </td>
                <td className="px-2 py-1.5">{failure.kind_label}</td>
                <td className="max-w-[320px] px-2 py-1.5">
                  <span className="block break-words">{failure.reason}</span>
                </td>
                <td className="max-w-[240px] px-2 py-1.5">
                  <span className="line-clamp-2 break-words text-text-secondary">
                    {failure.reply || "无回复"}
                  </span>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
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
    <label className="block text-sm">
      {label}
      <input
        value={value}
        placeholder={placeholder}
        onChange={(event) => onChange(event.target.value)}
        className="mt-1 w-full rounded-lg border border-border bg-surface px-3 py-2"
      />
    </label>
  );
}
