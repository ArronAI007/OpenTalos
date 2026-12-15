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
  normalizeRemoteDatasetId,
  parseLlmTaskLimit,
  resolveLlmBenchmarkSelection,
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
import styles from "./llm-eval.module.css";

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
        setSelectedBenchmarkIds(
          resolveLlmBenchmarkSelection(
            readStored(BENCHMARKS_STORAGE_KEY),
            llm.map((item) => item.id)
          )
        );
        benchmarkSelectionReady.current = true;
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
    if (!benchmarkSelectionReady.current) return;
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
    // Only explicitly checked, imported benchmarks may run. Falling back to the
    // selected detail row here used to run an unchecked benchmark.
    return checkedBenchmarks.filter((item) => item.installed);
  }, [checkedBenchmarks]);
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
    const ids = new Set(checkedBenchmarks.map((item) => item.id));
    return matrix.benchmarks.filter((row) => ids.has(row.id));
  }, [matrix, checkedBenchmarks]);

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

  const matrixRuns = useMemo(
    () =>
      runs.filter(
        (run) =>
          run.target?.kind === "llm" &&
          run.benchmark_id !== null &&
          selectedBenchmarkIds.has(run.benchmark_id)
      ),
    [runs, selectedBenchmarkIds]
  );
  const activeMatrixRuns = useMemo(
    () => matrixRuns.filter(isActiveRun),
    [matrixRuns]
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

  const activeRunCount = activeMatrixRuns.length;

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
    if (selectedTargets.length === 0) {
      setError("请至少选择一个可用的大模型");
      return;
    }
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
    const dataset = normalizeRemoteDatasetId(remoteSource, remoteDataset);
    if (!dataset) {
      setError("请填写数据集 ID 或 HuggingFace / ModelScope 数据集页面 URL");
      return;
    }
    setBusy(true);
    setError(null);
    setNotice(null);
    try {
      const created = await importRemoteBenchmark({
        source: remoteSource,
        dataset,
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
        } 导入 ${created.name}（${dataset}）：${created.task_count} 个任务`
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
    <div className={styles.page}>
      <EvalTabs active="llm" />

      <header className={styles.masthead}>
        <div className={styles.mastheadMain}>
          <p className={styles.eyebrow}>模型评估记录</p>
          <h1 className={styles.title}>纯大模型评估矩阵</h1>
          <p className={styles.description}>
            多选 Benchmark 与模型，生成一张可直接比较的二维评估表；每一列都是一个模型，每一行都是一个按官方规则折算的评估集。
          </p>
        </div>
        <div className={styles.statusRail}>
          <span className={`${styles.statusPill} ${styles.statusPillStrong}`}>
            {`${installedCount} / ${benchmarks.length} 个评估集已导入`}
          </span>
          <span className={styles.statusPill}>
            {`${checkedBenchmarks.length} 个 Benchmark`}
          </span>
          <span className={styles.statusPill}>
            {`${selectedTargets.length} 个模型`}
          </span>
        </div>
      </header>

      {error && <div className={styles.error} role="alert">{error}</div>}
      {notice && <div className={styles.notice}>{notice}</div>}

      <section className={styles.runBar} aria-label="评估运行摘要">
        <div className={styles.runMetrics}>
          <div className={styles.runMetric}>
            <span className={styles.runMetricLabel}>Benchmarks</span>
            <strong className={styles.runMetricValue}>
              {runBenchmarks.length}
            </strong>
            <span className={styles.runMetricHint}>
              {`已选 ${checkedBenchmarks.length} · 待导入 ${
                checkedBenchmarks.filter((item) => !item.installed).length
              }`}
            </span>
          </div>
          <div className={styles.runMetric}>
            <span className={styles.runMetricLabel}>模型</span>
            <strong className={styles.runMetricValue}>
              {selectedTargets.length}
            </strong>
            <span className={styles.runMetricHint}>
              {`${
                availableTargets.filter((target) => target.available).length
              } 个可用 · 可多选`}
            </span>
          </div>
          <div className={styles.runMetric}>
            <span className={styles.runMetricLabel}>计划评估</span>
            <strong className={styles.runMetricValue}>
              {plannedEvaluations}
            </strong>
            <span className={styles.runMetricHint}>
              {`${plannedTaskTotal} 题 × ${selectedTargets.length} 个模型`}
            </span>
          </div>
        </div>
        <div className={styles.runActions}>
          <button
            type="button"
            disabled={
              busy ||
              runBenchmarks.length === 0 ||
              selectedTargets.length === 0
            }
            onClick={() => void handleRun()}
            className={styles.runPrimary}
          >
            {busy ? "提交中…" : "运行所选矩阵"}
          </button>
          <button
            type="button"
            className={styles.secondaryButton}
            onClick={() =>
              document
                .getElementById("llm-eval-config")
                ?.scrollIntoView({ behavior: "smooth", block: "start" })
            }
          >
            调整评估范围
          </button>
        </div>
      </section>

      {activeMatrixRuns.length > 0 && (
        <div className={styles.notice}>
          {`正在评估 ${activeMatrixRuns.length} 条运行；完成后矩阵会自动刷新。`}
        </div>
      )}

      <section className={styles.matrixPanel} aria-labelledby="llm-matrix-title">
        <div className={styles.sectionHeader}>
          <div>
            <p className={styles.sectionKicker}>评估结果</p>
            <h2 id="llm-matrix-title" className={styles.sectionTitle}>
              Benchmark × 模型
            </h2>
            <p className={styles.sectionDescription}>
              每格为该模型在该 Benchmark 上的最新结果：分数、样本覆盖、平均耗时、Token 与失败数统一展示在同一张表中。
            </p>
          </div>
          <span className={styles.dimensionBadge}>
            <strong>
              {matrixRows.length} × {matrixTargets.length}
            </strong>
            <small>Benchmark × 模型</small>
          </span>
        </div>
        <ScoreMatrix
          rows={matrixRows}
          targets={matrixTargets}
          selectedBenchmarkId={selectedBenchmarkId}
          onSelectBenchmark={setSelectedBenchmarkId}
        />
      </section>

      <div id="llm-eval-config" className={styles.selectionGrid}>
        <article className={styles.panel}>
          <div className={styles.panelHeader}>
            <div>
              <h2 className={styles.panelTitle}>1. 选择 Benchmark</h2>
              <p className={styles.panelMeta}>
                {`已选 ${checkedBenchmarks.length} · 可运行 ${runBenchmarks.length}`}
              </p>
            </div>
            <div className={styles.panelTools}>
              <button
                type="button"
                className={styles.quietButton}
                onClick={() =>
                  setSelectedBenchmarkIds(
                    new Set(benchmarks.map((benchmark) => benchmark.id))
                  )
                }
              >
                全选
              </button>
              <button
                type="button"
                className={styles.quietButton}
                onClick={() => setSelectedBenchmarkIds(new Set())}
              >
                清空
              </button>
            </div>
          </div>

          <div className={styles.choiceList}>
            {benchmarks.map((benchmark) => {
              const active = selectedBenchmark?.id === benchmark.id;
              return (
                <div
                  key={benchmark.id}
                  className={`${styles.choice} ${
                    active ? styles.choiceActive : ""
                  } ${benchmark.installed ? "" : styles.choiceUnavailable}`}
                >
                  <input
                    type="checkbox"
                    checked={selectedBenchmarkIds.has(benchmark.id)}
                    onChange={() => toggleBenchmark(benchmark.id)}
                    aria-label={`选择 ${benchmark.name}`}
                    className={styles.choiceCheckbox}
                  />
                  <button
                    type="button"
                    aria-pressed={active}
                    onClick={() => setSelectedBenchmarkId(benchmark.id)}
                    className={styles.choiceBody}
                  >
                    <span className={styles.choiceName}>{benchmark.name}</span>
                    <span className={styles.choiceMeta}>
                      {`${benchmark.category} · ${
                        selectedBenchmarkIds.has(benchmark.id)
                          ? "已进入矩阵"
                          : "点击勾选加入矩阵"
                      }`}
                    </span>
                  </button>
                  <span className={styles.choiceCount}>
                    {benchmark.installed
                      ? `${benchmark.task_count} 题`
                      : "待导入"}
                  </span>
                </div>
              );
            })}
            {benchmarks.length === 0 && (
              <p className={styles.hint}>还没有可用的纯大模型 Benchmark。</p>
            )}
          </div>

          <details className={styles.importPanel}>
            <summary className={styles.importToggle}>
              从 HuggingFace / ModelScope 导入数据集
            </summary>
            <div className={styles.importBody}>
              <div
                className={styles.sourceSwitch}
                role="group"
                aria-label="数据集来源"
              >
                {(["huggingface", "modelscope"] as const).map((source) => (
                  <button
                    key={source}
                    type="button"
                    aria-pressed={remoteSource === source}
                    onClick={() => setRemoteSource(source)}
                    className={`${styles.sourceButton} ${
                      remoteSource === source ? styles.sourceButtonActive : ""
                    }`}
                  >
                    {source === "huggingface" ? "HuggingFace" : "ModelScope"}
                  </button>
                ))}
              </div>
              <TextField
                label="数据集 ID 或页面 URL"
                value={remoteDataset}
                placeholder={
                  remoteSource === "huggingface"
                    ? "openai/gsm8k 或 huggingface.co/datasets/…"
                    : "AI-ModelScope/gsm8k 或 modelscope.cn/datasets/…"
                }
                onChange={setRemoteDataset}
              />
              <div className={`${styles.formGrid} ${styles.formGridTwo}`}>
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
              <div className={`${styles.formGrid} ${styles.formGridTwo}`}>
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
              <div className={styles.importAction}>
                <button
                  type="button"
                  disabled={busy}
                  onClick={() => void handleRemoteImport()}
                  className={styles.secondaryButton}
                >
                  下载并创建 Benchmark
                </button>
                <span className={styles.panelMeta}>
                  支持 parquet / jsonl / json / csv，自动识别题目、选项与答案字段。
                </span>
              </div>
            </div>
          </details>

          {selectedBenchmark && (
            <details className={styles.detailBox}>
              <summary>
                {`查看 ${selectedBenchmark.name} 的判分、来源与文件导入`}
              </summary>
              <p className={styles.hint}>
                {selectedBenchmark.description}
              </p>
              <dl className={styles.detailGrid}>
                <dt>判分</dt>
                <dd>{selectedBenchmark.scoring}</dd>
                <dt>数据集</dt>
                <dd>
                  {selectedBenchmark.dataset_label ??
                    selectedBenchmark.install_hint}
                </dd>
                {selectedBenchmark.dataset_license && (
                  <>
                    <dt>许可</dt>
                    <dd>{selectedBenchmark.dataset_license}</dd>
                  </>
                )}
                <dt>来源</dt>
                <dd>
                  <Link
                    href={selectedBenchmark.source_url}
                    target="_blank"
                    rel="noreferrer"
                    className={styles.detailLink}
                  >
                    {selectedBenchmark.remote_dataset ??
                      selectedBenchmark.source_url}
                  </Link>
                </dd>
              </dl>
              {selectedBenchmark.dataset_note && (
                <p className={styles.hint}>{selectedBenchmark.dataset_note}</p>
              )}
              <div className={styles.importAction}>
                <button
                  type="button"
                  disabled={busy}
                  onClick={() => void handleImport()}
                  className={styles.secondaryButton}
                >
                  {busy ? "处理中…" : "导入公开数据集"}
                </button>
                <label
                  className={`${styles.secondaryButton} ${
                    busy ? styles.choiceUnavailable : ""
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
                <span className={styles.panelMeta}>
                  {selectedBenchmark.installed
                    ? `已安装 ${selectedBenchmark.task_count} 个任务`
                    : "尚未导入任务"}
                </span>
              </div>
              {selectedBenchmark.installed && (
                <label className={styles.field}>
                  本次每个 Benchmark 评估条数
                  <select
                    value={limitValue}
                    onChange={(event) => setLimitValue(event.target.value)}
                    className={styles.input}
                  >
                    <option value="10">均匀抽样 10 条</option>
                    <option value="20">均匀抽样 20 条</option>
                    <option value="50">均匀抽样 50 条</option>
                    <option value="200">均匀抽样 200 条</option>
                    <option value="all">
                      全部 {selectedBenchmark.task_count} 条
                    </option>
                  </select>
                  <span className={styles.hint}>
                    将评估 {runBenchmarks.length} 个 Benchmark（共{" "}
                    {plannedTaskTotal} 题）× {selectedTargets.length} 个模型 ={" "}
                    {plannedEvaluations} 次。
                  </span>
                </label>
              )}
            </details>
          )}
        </article>

        <article className={styles.panel}>
          <div className={styles.panelHeader}>
            <div>
              <h2 className={styles.panelTitle}>2. 选择大模型</h2>
              <p className={styles.panelMeta}>
                {`已选 ${selectedTargets.length} · 每个模型成为矩阵的一列`}
              </p>
            </div>
            <div className={styles.panelTools}>
              <button
                type="button"
                className={styles.quietButton}
                onClick={() =>
                  setSelectedTargetKeys(
                    new Set(
                      availableTargets
                        .filter((target) => target.available)
                        .map(targetKey)
                    )
                  )
                }
              >
                全选
              </button>
              <button
                type="button"
                className={styles.quietButton}
                onClick={() => setSelectedTargetKeys(new Set())}
              >
                清空
              </button>
            </div>
          </div>

          <div className={styles.choiceList}>
            {availableTargets.map((target) => {
              const key = targetKey(target);
              const checked = selectedTargetKeys.has(key);
              return (
                <label
                  key={key}
                  className={`${styles.choice} ${
                    checked ? styles.choiceActive : ""
                  } ${target.available ? "" : styles.choiceUnavailable}`}
                >
                  <input
                    type="checkbox"
                    checked={checked}
                    disabled={!target.available}
                    onChange={() => toggleTarget(key)}
                    className={styles.choiceCheckbox}
                  />
                  <span className={styles.choiceBody}>
                    <span className={styles.choiceName}>
                      {target.label || target.model || target.target_id}
                    </span>
                    <span className={styles.choiceMeta}>
                      {target.available
                        ? llmTargetSummary(target)
                        : target.reason || "缺少模型或 API Key，配置后可用"}
                    </span>
                  </span>
                </label>
              );
            })}
            {availableTargets.length === 0 && (
              <p className={styles.hint}>
                还没有可用的大模型：请在 .env 配置 MODEL_NAME / MODEL_API_KEY，或在下方添加自定义模型。
              </p>
            )}
          </div>

          <details className={styles.importPanel}>
            <summary className={styles.importToggle}>添加自定义模型</summary>
            <div className={styles.importBody}>
              <div className={`${styles.formGrid} ${styles.formGridTwo}`}>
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
              </div>
              <label className={styles.field}>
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
                  className={styles.input}
                >
                  <option value="openai-compatible">OpenAI 兼容</option>
                  <option value="anthropic">Anthropic</option>
                </select>
              </label>
              <div className={`${styles.formGrid} ${styles.formGridTwo}`}>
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
              </div>
              <div className={`${styles.formGrid} ${styles.formGridTwo}`}>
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
                className={styles.secondaryButton}
              >
                添加并选中
              </button>
              <p className={styles.hint}>
                本机/内网地址默认被拒绝（防止 SSRF）；评测本地服务时请把主机名加入
                AGENTEVAL_LLM_ALLOWED_HOSTS。
              </p>
            </div>
          </details>
        </article>
      </div>

      <section className={styles.leaderboardPanel}>
        <div className={styles.sectionHeader}>
          <div>
            <p className={styles.sectionKicker}>明细与诊断</p>
            <h2 className={styles.sectionTitle}>
              所选 Benchmark 明细：{selectedBenchmark?.name ?? "—"}
            </h2>
            <p className={styles.sectionDescription}>
              每个模型仅采用每个任务的最新一次结果；可展开失败样本和单次运行报告。
            </p>
          </div>
          {selectedBenchmark && (
            <span className={styles.statusPill}>
              {selectedBenchmark.task_count} 个可用任务
            </span>
          )}
        </div>
        {leaderboard.length === 0 ? (
          <p className={styles.sectionDescription}>
            尚无排行榜成绩。导入任务并运行至少一个大模型后会显示排名。
          </p>
        ) : (
          <div className={styles.matrixScroll}>
            <table className={styles.leaderboardTable}>
              <thead>
                <tr>
                  <th>排名</th>
                  <th>模型</th>
                  <th title="与业界排行榜一致：按该 Benchmark 的官方指标给出 0-100 分">
                    分数 ({selectedBenchmark?.metric ?? "Acc"}, %)
                  </th>
                  <th>样本数</th>
                  <th>超时 / 错误</th>
                  <th>平均耗时</th>
                  <th>Token</th>
                  <th>最近运行 ↓</th>
                  <th className="text-right">操作</th>
                </tr>
              </thead>
              <tbody>
                {leaderboard.map((entry) => {
                  const key = targetKey(entry.target);
                  const latest = latestRunsByTarget.get(key);
                  return (
                    <Fragment key={key}>
                      <tr>
                        <td className="font-mono">#{entry.rank}</td>
                        <td>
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
                        <td>
                          {typeof entry.score === "number" ? (
                            <>
                              <p className="text-base font-semibold tabular-nums">
                                {entry.score.toFixed(2)}
                              </p>
                              {entry.passed !== null && entry.failed !== null ? (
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
                        <td className="tabular-nums">{entry.scored}</td>
                        <td className="tabular-nums text-xs">
                          {entry.timeouts} / {entry.errors}
                        </td>
                        <td className="tabular-nums">
                          {typeof entry.avg_latency_ms === "number"
                            ? `${(entry.avg_latency_ms / 1000).toFixed(1)}s`
                            : "—"}
                        </td>
                        <td className="tabular-nums">
                          {typeof entry.total_tokens === "number"
                            ? entry.total_tokens
                            : "—"}
                        </td>
                        <td className="text-xs text-text-secondary">
                          {formatTime(entry.last_run_at)}
                        </td>
                        <td className="text-right">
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
      </section>
    </div>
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
    <label className={styles.field}>
      {label}
      <input
        value={value}
        placeholder={placeholder}
        onChange={(event) => onChange(event.target.value)}
        className={styles.input}
      />
    </label>
  );
}
