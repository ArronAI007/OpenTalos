"use client";

import { Suspense, useCallback, useEffect, useMemo, useRef, useState } from "react";
import Link from "next/link";
import { useSearchParams } from "next/navigation";

import { AgentRLWorkspace } from "@/components/agentrl/AgentRLWorkspace";
import {
  AGENTEVAL_URL,
  createAgentEvalBenchmarkRuns,
  createAgentEvalRun,
  createAgentEvalTask,
  deleteAgentEvalTask,
  getAgentEvalCapabilities,
  getAgentEvalFailures,
  getAgentEvalReport,
  importAgentEvalOfficialScores,
  importBenchmarkDataset,
  installAgentEvalBenchmarkTasks,
  listActiveAgentEvalRuns,
  listAgentEvalRuns,
  listAgentEvalTasks,
  listAgentEvalTargets,
  updateAgentEvalSettings,
  type AgentEvalBenchmark,
  type AgentEvalCapabilities,
  type AgentEvalFailure,
  type AgentEvalMatrixRow,
  type AgentEvalMatrixTarget,
  type AgentEvalReport,
  type AgentEvalRunSummary,
  type AgentEvalScoreMatrix,
  type AgentEvalTarget,
  type AgentEvalTargetPreset,
  type AgentEvalTask,
  type AgentEvalTaskRecord,
} from "@/lib/agenteval-api";
import {
  batchSettled,
  isActiveRun,
  mergeActiveRuns,
  sortByTimeDesc,
} from "@/lib/eval-runs";
import { ErrorState } from "@/components/ui/ErrorState";
import { PageSkeleton } from "@/components/ui/PageSkeleton";
import { TrashIcon } from "@/components/ui/icons";
import { DatasetHelp } from "./dataset-help";
import { EvalTabs, resolveEvalView } from "./eval-tabs";
import { LlmEvaluationCenter } from "./llm-eval";
import { ScoreMatrix } from "./score-matrix";
import {
  cachedEvalBenchmarks,
  cachedEvalMatrix,
  cachedEvalTargets,
  invalidateEvalCache,
  peekEvalBenchmarks,
  peekEvalMatrix,
  peekEvalTargets,
} from "@/lib/eval-cache";
import { matrixTargetsBySource } from "@/lib/eval-matrix";

const EMPTY_WORKSPACE = JSON.stringify(
  {
    files: [],
    databases: [],
  },
  null,
  2
);

const EMPTY_FINAL_STATE = JSON.stringify(
  {
    files: [],
    databases: [],
    pages: [],
  },
  null,
  2
);

const BENCHMARK_STORAGE_KEY = "opentalos.eval.benchmark";
const AGENT_BENCHMARKS_STORAGE_KEY = "opentalos.eval.agent.benchmarks";
const EVAL_LIMIT_STORAGE_KEY = "opentalos.eval.limit";
const TARGETS_STORAGE_KEY = "opentalos.eval.targets";

function readStoredString(key: string): string | null {
  if (typeof window === "undefined") return null;
  try {
    return window.localStorage.getItem(key);
  } catch {
    return null;
  }
}

function writeStoredString(key: string, value: string): void {
  if (typeof window === "undefined") return;
  try {
    window.localStorage.setItem(key, value);
  } catch {
    // Storage may be unavailable (private mode); the selection is only a nicety.
  }
}

function resolveAgentBenchmarkSelection(
  stored: string | null,
  availableIds: readonly string[]
): Set<string> {
  const available = new Set(availableIds);
  if (stored === null) return available;
  const selected = new Set(
    stored.split(",").filter((id) => id && available.has(id))
  );
  if (stored !== "" && selected.size === 0) return available;
  return selected;
}

function terms(value: string): string[] {
  return value
    .split(/[\n,，]/)
    .map((item) => item.trim())
    .filter(Boolean);
}

function optionalNumber(value: string): number | null {
  const trimmed = value.trim();
  if (!trimmed) return null;
  const parsed = Number(trimmed);
  if (!Number.isFinite(parsed) || parsed < 0) {
    throw new Error("数量必须是非负数字");
  }
  return Math.floor(parsed);
}

function parseObject(value: string, label: string): Record<string, unknown> {
  try {
    const parsed = JSON.parse(value || "{}");
    if (!parsed || Array.isArray(parsed) || typeof parsed !== "object") {
      throw new Error(`${label}必须是 JSON 对象`);
    }
    return parsed as Record<string, unknown>;
  } catch (error) {
    if (error instanceof Error && error.message.includes("JSON 对象")) throw error;
    throw new Error(`${label}不是有效 JSON`);
  }
}

function formatTime(value: string | null): string {
  return value ? value.replace("T", " ").slice(0, 19) : "—";
}

function statusLabel(status: AgentEvalRunSummary["status"]): string {
  return {
    queued: "排队中",
    running: "运行中",
    completed: "已完成",
    failed: "失败",
  }[status];
}

function ReportView({ report }: { report: AgentEvalReport }) {
  const stateChecks = report.final_state_score.checks;
  const tokens = report.result.usage.total_tokens;
  return (
    <div className="space-y-4 border-t border-border p-4 text-sm">
      <div className="grid gap-2 sm:grid-cols-2 xl:grid-cols-5">
        <Metric
          label="最终回复"
          value={
            report.manifest.scoring_mode === "record"
              ? "仅记录"
              : report.score.passed
                ? "通过"
                : "失败"
          }
          detail={
            report.manifest.scoring_mode === "record"
              ? "执行型评估集，需官方 harness 判定"
              : undefined
          }
          good={
            report.manifest.scoring_mode === "record"
              ? undefined
              : report.score.passed
          }
        />
        <Metric
          label="工具轨迹"
          value={report.tool_score.passed ? "通过" : "失败"}
          detail={`${report.tool_score.call_count} 次 · ${report.tool_score.failure_count} 失败`}
          good={report.tool_score.passed}
        />
        <Metric
          label="终态断言"
          value={report.final_state_score.passed ? "通过" : "失败"}
          detail={`${stateChecks.length} 项`}
          good={report.final_state_score.passed}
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
        />
      </div>

      <div className="grid gap-3 lg:grid-cols-2">
        <div className="rounded-lg border border-border p-3">
          <h4 className="font-medium">执行证据</h4>
          <dl className="mt-2 grid grid-cols-[120px_1fr] gap-y-1 text-xs">
            <dt className="text-text-secondary">Session</dt>
            <dd className="break-all font-mono">{report.result.session_id ?? "—"}</dd>
            <dt className="text-text-secondary">评估目标</dt>
            <dd>
              {report.manifest.target_label ||
                (report.manifest.target_kind === "opentalos"
                  ? "OpenTalos"
                  : report.manifest.target_id)}
            </dd>
            <dt className="text-text-secondary">Benchmark</dt>
            <dd>{report.manifest.benchmark_id ?? "自定义任务"}</dd>
            <dt className="text-text-secondary">模型</dt>
            <dd>{report.manifest.model_name ?? "—"}</dd>
            <dt className="text-text-secondary">轮次</dt>
            <dd>{report.manifest.turn_count}</dd>
            <dt className="text-text-secondary">Workspace</dt>
            <dd>{report.manifest.workspace_enabled ? "已隔离" : "未启用"}</dd>
            <dt className="text-text-secondary">OpenTalos</dt>
            <dd className="truncate">{report.manifest.base_url}</dd>
          </dl>
          {report.result.error && (
            <p className="mt-2 rounded bg-red-50 p-2 text-xs text-red-700">
              {report.result.error}
            </p>
          )}
        </div>
        <div className="rounded-lg border border-border p-3">
          <h4 className="font-medium">最终回复</h4>
          <pre className="mt-2 max-h-56 overflow-auto whitespace-pre-wrap rounded bg-sidebar p-2 text-xs">
            {report.result.reply || "无回复"}
          </pre>
        </div>
      </div>

      {stateChecks.length > 0 && (
        <div className="rounded-lg border border-border p-3">
          <h4 className="font-medium">终态检查</h4>
          <div className="mt-2 divide-y divide-border">
            {stateChecks.map((check, index) => (
              <div
                key={`${check.kind}:${check.target}:${index}`}
                className="grid gap-1 py-2 text-xs sm:grid-cols-[80px_1fr_auto]"
              >
                <span className="text-text-secondary">{check.kind}</span>
                <span className="break-all font-mono">{check.target}</span>
                <span className={check.passed ? "text-emerald-700" : "text-red-600"}>
                  {check.passed ? "通过" : check.detail}
                </span>
              </div>
            ))}
          </div>
        </div>
      )}

      {report.tool_score.missing.length > 0 ||
      report.tool_score.forbidden.length > 0 ? (
        <p className="text-xs text-red-600">
          工具断言失败
          {report.tool_score.missing.length > 0
            ? ` · 缺少 ${report.tool_score.missing.join("、")}`
            : ""}
          {report.tool_score.forbidden.length > 0
            ? ` · 禁止 ${report.tool_score.forbidden.join("、")}`
            : ""}
        </p>
      ) : null}
    </div>
  );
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

function EvalScope() {
  const view = resolveEvalView(useSearchParams().get("scope"));
  if (view === "agentrl") {
    return (
      <div>
        <div className="px-6 pt-6">
          <EvalTabs active="agent" />
        </div>
        <AgentRLWorkspace section="evals" />
      </div>
    );
  }
  if (view === "llm") {
    return <LlmEvaluationCenter />;
  }
  if (view === "custom") {
    return <EvaluationCenterPage mode="custom" />;
  }
  if (view === "advanced") {
    return <GeneralEvalPage />;
  }
  return <EvaluationCenterPage mode="benchmark" />;
}

function EvaluationCenterPage({
  mode,
}: {
  mode: "benchmark" | "custom";
}) {
  const [benchmarks, setBenchmarks] = useState<AgentEvalBenchmark[] | null>(
    () => {
      const cached = peekEvalBenchmarks();
      return cached
        ? cached.filter((item) => !item.target_kinds.includes("llm"))
        : null;
    }
  );
  const [targets, setTargets] = useState<AgentEvalTargetPreset[]>(() =>
    (peekEvalTargets() ?? []).filter((target) => target.kind !== "llm")
  );
  // Selection survives a sidebar switch: /eval is unmounted every time the user
  // leaves it, which used to reset the benchmark and agent selection.
  const [selectedBenchmarkId, setSelectedBenchmarkId] = useState(
    () => readStoredString(BENCHMARK_STORAGE_KEY) ?? ""
  );
  const [selectedTargetKeys, setSelectedTargetKeys] = useState<Set<string>>(
    () => {
      const stored = readStoredString(TARGETS_STORAGE_KEY);
      const keys = new Set(
        stored ? stored.split(",").filter(Boolean) : []
      );
      return keys.size ? keys : new Set(["opentalos:opentalos:"]);
    }
  );
  const [selectedBenchmarkIds, setSelectedBenchmarkIds] = useState<Set<string>>(
    () => new Set()
  );
  const selectionReadyRef = useRef(false);
  const customTaskCounterRef = useRef(0);
  const [matrix, setMatrix] = useState<AgentEvalScoreMatrix | null>(() =>
    peekEvalMatrix("agent")
  );
  const [failureView, setFailureView] = useState<{
    benchmarkName: string;
    targetLabel: string;
    failures: AgentEvalFailure[];
  } | null>(null);
  const [failureLoading, setFailureLoading] = useState(false);
  const [failureError, setFailureError] = useState<string | null>(null);
  const [limit, setLimit] = useState(() => readStoredString(EVAL_LIMIT_STORAGE_KEY) ?? "20");
  const [runAllTasks, setRunAllTasks] = useState(false);
  const [customAgentId, setCustomAgentId] = useState("custom-agent");
  const [customCommand, setCustomCommand] = useState("[]");
  const [customName, setCustomName] = useState("");
  const [customInstruction, setCustomInstruction] = useState("");
  const [customContains, setCustomContains] = useState("");
  const [customRuns, setCustomRuns] = useState<AgentEvalRunSummary[]>([]);
  const [activeRuns, setActiveRuns] = useState<AgentEvalRunSummary[]>([]);
  const [busy, setBusy] = useState(false);
  const [downloadBusy, setDownloadBusy] = useState(false);
  const [evalRunBusy, setEvalRunBusy] = useState(false);
  const [agentConcurrency, setAgentConcurrency] = useState<number | null>(null);
  const [settingsBusy, setSettingsBusy] = useState(false);
  const [targetTimeoutDrafts, setTargetTimeoutDrafts] = useState<
    Record<string, string>
  >({});
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  // Selection survives a sidebar switch, so it is written back on change.
  useEffect(() => {
    if (selectedBenchmarkId) {
      writeStoredString(BENCHMARK_STORAGE_KEY, selectedBenchmarkId);
    }
  }, [selectedBenchmarkId]);

  useEffect(() => {
    if (!benchmarks || selectionReadyRef.current) return;
    selectionReadyRef.current = true;
    setSelectedBenchmarkIds(
      resolveAgentBenchmarkSelection(
        readStoredString(AGENT_BENCHMARKS_STORAGE_KEY),
        benchmarks.map((item) => item.id)
      )
    );
  }, [benchmarks]);

  useEffect(() => {
    if (!selectionReadyRef.current) return;
    writeStoredString(
      AGENT_BENCHMARKS_STORAGE_KEY,
      Array.from(selectedBenchmarkIds).join(",")
    );
  }, [selectedBenchmarkIds]);

  useEffect(() => {
    if (selectedTargetKeys.size) {
      writeStoredString(TARGETS_STORAGE_KEY, [...selectedTargetKeys].join(","));
    }
  }, [selectedTargetKeys]);

  useEffect(() => {
    if (limit.trim()) writeStoredString(EVAL_LIMIT_STORAGE_KEY, limit.trim());
  }, [limit]);

  useEffect(() => {
    let active = true;
    void getAgentEvalCapabilities()
      .then((caps) => {
        if (active) setAgentConcurrency(caps.max_concurrency);
      })
      .catch(() => {
        // The select stays disabled until capabilities load.
      });
    return () => {
      active = false;
    };
  }, []);

  const refreshBenchmarks = useCallback(async (force = false) => {
    const [allBenchmarks, allTargets] = await Promise.all([
      cachedEvalBenchmarks(force),
      cachedEvalTargets(force),
    ]);
    // Agent evaluation pages list Agent suites and Agent targets only; the
    // pure-LLM suites/targets live on /eval (default view).
    const nextBenchmarks = allBenchmarks.filter(
      (item) => !item.target_kinds.includes("llm")
    );
    const nextTargets = allTargets.filter((target) => target.kind !== "llm");
    setBenchmarks(nextBenchmarks);
    setTargets(nextTargets);
    setSelectedBenchmarkId((current) => {
      if (current && nextBenchmarks.some((item) => item.id === current)) {
        return current;
      }
      return (
        nextBenchmarks.find((item) => item.installed)?.id ??
        nextBenchmarks[0]?.id ??
        ""
      );
    });
  }, []);

  useEffect(() => {
    let active = true;
    queueMicrotask(() => {
      refreshBenchmarks()
        .then(() => {
          if (!active) return;
          setError(null);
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
  }, [refreshBenchmarks]);

  const loadMatrix = useCallback(async (force = false) => {
    try {
      setMatrix(await cachedEvalMatrix("agent", force));
    } catch {
      // The score matrix is supplementary: keep the previous one on errors.
    }
  }, []);

  const refreshLeaderboard = useCallback(async (benchmarkId: string, force = false) => {
    void benchmarkId;
    await loadMatrix(force);
  }, [loadMatrix]);

  const refreshCustomRuns = useCallback(async () => {
    const runs = await listAgentEvalRuns();
    setCustomRuns(runs.filter((run) => run.benchmark_id === null));
  }, []);

  useEffect(() => {
    if (mode !== "custom") return;
    let active = true;
    queueMicrotask(() => {
      refreshCustomRuns()
        .then(() => {
          if (active) setError(null);
        })
        .catch((reason) => {
          if (active) {
            setError(
              reason instanceof Error ? reason.message : "评估结果加载失败"
            );
          }
        });
    });
    return () => {
      active = false;
    };
  }, [mode, refreshCustomRuns]);

  useEffect(() => {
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
  }, [refreshLeaderboard, selectedBenchmarkId]);

  const activeRunCount = useMemo(
    () =>
      activeRuns.filter(
        (run) => run.status === "queued" || run.status === "running"
      ).length,
    [activeRuns]
  );

  // Custom-mode run tracking keeps the original per-session progress bar.
  const inFlightRunIds = useRef<Set<string>>(new Set());
  const syncCustomRuns = useCallback(async () => {
    const runs = await listAgentEvalRuns();
    const inFlight = runs.filter(isActiveRun);
    const settled = batchSettled(inFlightRunIds.current, inFlight);
    inFlightRunIds.current = new Set(inFlight.map((run) => run.id));
    setActiveRuns((current) => mergeActiveRuns(current, runs));
    if (settled) await refreshCustomRuns();
  }, [refreshCustomRuns]);

  useEffect(() => {
    if (mode !== "custom") return;
    let cancelled = false;
    const tick = () => {
      void syncCustomRuns().catch((reason) => {
        if (!cancelled) {
          setError(
            reason instanceof Error ? reason.message : "运行状态刷新失败"
          );
        }
      });
    };
    tick();
    const timer = window.setInterval(tick, activeRunCount ? 2500 : 10000);
    const onVisibilityChange = () => {
      if (document.visibilityState === "visible") tick();
    };
    document.addEventListener("visibilitychange", onVisibilityChange);
    return () => {
      cancelled = true;
      window.clearInterval(timer);
      document.removeEventListener("visibilitychange", onVisibilityChange);
    };
  }, [activeRunCount, mode, syncCustomRuns]);

  // Benchmark mode discovers all active agent runs (untruncated) so the
  // progress panel names the datasets actually running / still queued.
  useEffect(() => {
    if (mode !== "benchmark") return;
    let cancelled = false;
    void listActiveAgentEvalRuns()
      .then((runs) => {
        if (cancelled) return;
        setActiveRuns(
          runs.filter(
            (run) => run.target?.kind !== "llm" && run.benchmark_id !== null
          )
        );
      })
      .catch(() => {
        // Supplementary state: retry on the next poll.
      });
    return () => {
      cancelled = true;
    };
  }, [mode]);

  const benchmarkActiveRuns = useMemo(
    () =>
      activeRuns.filter(
        (run) =>
          isActiveRun(run) &&
          run.target?.kind !== "llm" &&
          run.benchmark_id !== null
      ),
    [activeRuns]
  );
  const hasActiveBenchmarkRuns = benchmarkActiveRuns.length > 0;
  useEffect(() => {
    if (mode !== "benchmark" || !hasActiveBenchmarkRuns) return;
    let cancelled = false;
    const tick = async () => {
      try {
        const listed = (await listActiveAgentEvalRuns()).filter(
          (run) => run.target?.kind !== "llm" && run.benchmark_id !== null
        );
        if (cancelled) return;
        invalidateEvalCache({ matrix: true, leaderboards: true });
        await loadMatrix(true);
        if (cancelled) return;
        setActiveRuns(listed);
      } catch {
        // Retry on the next tick.
      }
    };
    const timer = window.setInterval(() => void tick(), 2500);
    return () => {
      cancelled = true;
      window.clearInterval(timer);
    };
  }, [hasActiveBenchmarkRuns, loadMatrix, mode]);

  if (!benchmarks) {
    return error ? (
      <section className="space-y-4 p-6">
        <EvalTabs active="agent" />
        <ErrorState message={error} />
      </section>
    ) : (
      <PageSkeleton />
    );
  }

  const selectedBenchmark =
    benchmarks.find((item) => item.id === selectedBenchmarkId) ?? benchmarks[0];
  const selectedTargets = targets.filter(
    (target) =>
      target.available &&
      selectedTargetKeys.has(
        `${target.kind}:${target.target_id}:${target.agent_id ?? ""}`
      )
  );
  const matrixSplit = matrixTargetsBySource(matrix?.targets ?? []);
  const officialMatrixTargets = matrixSplit.official;
  const localMatrixTargets = matrixSplit.local;
  const checkedBenchmarks = benchmarks.filter((item) =>
    selectedBenchmarkIds.has(item.id)
  );
  const runBenchmarks = checkedBenchmarks.filter((item) => item.installed);
  const uninstalledChecked = checkedBenchmarks.filter((item) => !item.installed);
  const visibleRows = (() => {
    const allRows = matrix?.benchmarks ?? [];
    if (checkedBenchmarks.length === 0) return allRows;
    const ids = new Set(checkedBenchmarks.map((item) => item.id));
    return allRows.filter((row) => ids.has(row.id));
  })();
  const localMatrixRows = visibleRows;
  const officialMatrixRows = visibleRows;
  const installedCount = benchmarks.filter((item) => item.installed).length;

  const taskLimitFor = (benchmark: AgentEvalBenchmark | undefined) => {
    const available = benchmark?.task_count ?? 0;
    if (runAllTasks) return available;
    const requested = Number(limit);
    if (!Number.isFinite(requested) || requested < 1) return available || 1;
    const clamped = Math.floor(requested);
    return available ? Math.min(clamped, available) : clamped;
  };
  const plannedTaskCount = taskLimitFor(selectedBenchmark);
  const plannedTaskTotal = runBenchmarks.reduce(
    (total, benchmark) => total + taskLimitFor(benchmark),
    0
  );
  const agentBenchmarkNames = new Map(
    benchmarks.map((item) => [item.id, item.name])
  );
  const activeBenchmarkGroups = (() => {
    const active = new Set<string>();
    const running = new Set<string>();
    let runningCount = 0;
    let queuedCount = 0;
    for (const run of benchmarkActiveRuns) {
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
  })();
  const evaluatingBenchmarkNames = Array.from(
    activeBenchmarkGroups.running
  ).map((id) => agentBenchmarkNames.get(id) ?? id);
  const pendingBenchmarkNameSet = new Set(
    activeBenchmarkGroups.active.filter(
      (id) => !activeBenchmarkGroups.running.has(id)
    )
  );
  if (evalRunBusy) {
    const activeSet = new Set(activeBenchmarkGroups.active);
    for (const benchmark of runBenchmarks) {
      if (!activeSet.has(benchmark.id)) pendingBenchmarkNameSet.add(benchmark.id);
    }
  }
  const pendingBenchmarkNames = Array.from(pendingBenchmarkNameSet).map(
    (id) => agentBenchmarkNames.get(id) ?? id
  );

  const handleImport = async (file: File) => {
    if (!selectedBenchmark) return;
    setBusy(true);
    setError(null);
    setNotice(null);
    try {
      const text = await file.text();
      const tasks = text
        .split(/\r?\n/)
        .filter((line) => line.trim())
        .map((line, index) => {
          try {
            return JSON.parse(line) as AgentEvalTask;
          } catch {
            throw new Error(`第 ${index + 1} 行不是有效 EvalTask JSON`);
          }
        });
      const installed = await installAgentEvalBenchmarkTasks(
        selectedBenchmark.id,
        tasks
      );
      invalidateEvalCache({ benchmarks: true, leaderboards: true, matrix: true });
      await refreshBenchmarks();
      await refreshLeaderboard(selectedBenchmark.id);
      setNotice(
        `已导入 ${installed.task_count} 个 ${selectedBenchmark.name} 任务`
      );
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "Benchmark 导入失败");
    } finally {
      setBusy(false);
    }
  };

  const handleInstallSample = async () => {
    if (!selectedBenchmark) return;
    setBusy(true);
    setError(null);
    setNotice(null);
    try {
      const sample: AgentEvalTask = {
        schema_version: 1,
        id: `sample-${selectedBenchmark.id}`,
        name: `${selectedBenchmark.name} 示例任务`,
        description: "仅用于验证评估流程，不代表官方 Benchmark 结果。",
        turns: [
          {
            content:
              "请原样回复 OPEN-TALOS-EVAL-OK，不要添加任何其他内容。",
          },
        ],
        agent_id: null,
        timeout_seconds: 120,
        expected_reply: {
          contains: ["OPEN-TALOS-EVAL-OK"],
          not_contains: [],
          case_sensitive: true,
        },
        expected_tools: {
          required_tools: [],
          forbidden_tools: [],
          max_calls: 0,
          max_failures: 0,
        },
        workspace: {},
        final_state: {},
        metadata: { source: "web-sample", evaluation_set: "sample" },
      };
      const installed = await installAgentEvalBenchmarkTasks(
        selectedBenchmark.id,
        [sample]
      );
      invalidateEvalCache({ benchmarks: true, leaderboards: true, matrix: true });
      await refreshBenchmarks();
      await refreshLeaderboard(selectedBenchmark.id);
      setNotice(
        `已安装 ${installed.task_count} 个示例任务；官方评估请导入官方 EvalTask JSONL`
      );
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "示例任务安装失败");
    } finally {
      setBusy(false);
    }
  };

  const handleOfficialScoreImport = async (file: File) => {
    if (!selectedBenchmark) return;
    setBusy(true);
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
      invalidateEvalCache({ leaderboards: true, matrix: true });
      await refreshLeaderboard(selectedBenchmark.id);
      setNotice(
        `已导入官方成绩：${record.target_label || record.target_id} · ${record.score.toFixed(2)} 分（${record.samples} 样本）`
      );
    } catch (reason) {
      setError(
        reason instanceof Error ? reason.message : "官方成绩导入失败"
      );
    } finally {
      setBusy(false);
    }
  };

  const handleDownloadDataset = async () => {
    if (!selectedBenchmark) return;
    setDownloadBusy(true);
    setError(null);
    setNotice(null);
    try {
      // Downloading is independent from running evaluations; when the dataset
      // already exists locally the button becomes an explicit re-download.
      const result = await importBenchmarkDataset(selectedBenchmark.id, {
        force: selectedBenchmark.installed,
      });
      if (result.skipped) {
        setNotice(
          result.message ??
            `本地已存在 ${selectedBenchmark.name} 数据集，跳过下载`
        );
        return;
      }
      invalidateEvalCache({ benchmarks: true, leaderboards: true, matrix: true });
      await refreshBenchmarks();
      await refreshLeaderboard(selectedBenchmark.id);
      const splits = Object.entries(result.splits)
        .map(([split, count]) => `${split} ${count}`)
        .join(" · ");
      setNotice(
        `已下载 ${selectedBenchmark.name} 官方数据 ${result.task_count} 条${
          splits ? `（${splits}）` : ""
        }${result.mode === "record" ? " · 执行型评估集，只记录运行" : ""}`
      );
    } catch (reason) {
      setError(
        reason instanceof Error ? reason.message : "数据集下载失败"
      );
    } finally {
      setDownloadBusy(false);
    }
  };

  const changeAgentConcurrency = async (next: number) => {
    setSettingsBusy(true);
    setError(null);
    try {
      const saved = await updateAgentEvalSettings({
        agent_concurrency: next,
      });
      setAgentConcurrency(saved.agent_concurrency);
      setNotice(`Agent 并发已设为 ${saved.agent_concurrency}`);
    } catch (reason) {
      setError(
        reason instanceof Error ? reason.message : "Agent 并发设置失败"
      );
    } finally {
      setSettingsBusy(false);
    }
  };

  const saveTargetTimeout = async (targetId: string) => {
    const raw = (targetTimeoutDrafts[targetId] ?? "").trim();
    let value: number | null = null;
    if (raw !== "") {
      const parsed = Number(raw);
      if (!Number.isFinite(parsed) || parsed < 1 || parsed > 3600) {
        setError("每题超时需在 1–3600 秒之间");
        return;
      }
      value = Math.round(parsed);
    }
    setSettingsBusy(true);
    setError(null);
    try {
      const saved = await updateAgentEvalSettings({
        target_timeouts: { [targetId]: value },
      });
      const savedTimeout = saved.target_timeouts?.[targetId] ?? null;
      setTargets((current) =>
        current.map((target) =>
          target.kind === "external" && target.target_id === targetId
            ? { ...target, timeout_seconds: savedTimeout }
            : target
        )
      );
      setTargetTimeoutDrafts((current) => {
        const next = { ...current };
        delete next[targetId];
        return next;
      });
      setNotice(
        savedTimeout
          ? `${targetId} 每题超时已设为 ${savedTimeout}s`
          : `${targetId} 每题超时已恢复任务默认`
      );
    } catch (reason) {
      setError(
        reason instanceof Error ? reason.message : "超时设置失败"
      );
    } finally {
      setSettingsBusy(false);
    }
  };

  const openFailureSamples = async (
    row: AgentEvalMatrixRow,
    target: AgentEvalMatrixTarget
  ) => {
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
        agent_id: target.agent_id ?? null,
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
  };

  const handleRun = async () => {
    if (!selectedTargets.length) {
      setError("请至少选择一个可用的 Agent");
      return;
    }
    setEvalRunBusy(true);
    setError(null);
    setNotice(null);
    try {
      const requestTargets = selectedTargets.map((target) => ({
        kind: target.kind,
        target_id: target.target_id,
        label: target.label,
        agent_id: target.agent_id,
        command: target.command,
        env: target.env,
        timeout_seconds: target.timeout_seconds ?? null,
      }));
      if (mode === "custom") {
        const instruction = customInstruction.trim();
        if (!instruction) throw new Error("任务指令不能为空");
        const task: AgentEvalTask = {
          schema_version: 1,
          id: `custom-${(customTaskCounterRef.current += 1).toString(36)}`,
          name: customName.trim() || instruction.slice(0, 32),
          description: "",
          turns: [{ content: instruction }],
          agent_id: null,
          timeout_seconds: 120,
          expected_reply: {
            contains: terms(customContains),
            not_contains: [],
            case_sensitive: false,
          },
          expected_tools: {
            required_tools: [],
            forbidden_tools: [],
            max_calls: null,
            max_failures: null,
          },
          workspace: {},
          final_state: {},
          metadata: { source: "web", evaluation_set: "custom" },
        };
        const created = await createAgentEvalTask(task);
        const runs = await Promise.all(
          requestTargets.map((target) =>
            createAgentEvalRun(created.id, target)
          )
        );
        setActiveRuns(runs);
        setCustomRuns((current) => [...runs, ...current]);
        setNotice(`已提交 1 个自定义任务 × ${runs.length} 个 Agent`);
        return;
      }
      if (runBenchmarks.length === 0) {
        throw new Error(
          uninstalledChecked.length > 0
            ? "勾选的 Benchmark 尚未导入数据集，请先在左侧导入数据集（公开数据集或手动导入）后再运行评估"
            : "请至少勾选一个已导入数据的 Benchmark"
        );
      }
      const createdRuns: AgentEvalRunSummary[] = [];
      let taskTotal = 0;
      for (const benchmark of runBenchmarks) {
        const response = await createAgentEvalBenchmarkRuns(
          benchmark.id,
          requestTargets,
          taskLimitFor(benchmark)
        );
        createdRuns.push(...response.runs);
        taskTotal += response.task_count;
        setActiveRuns((current) => [...response.runs, ...current]);
      }
      invalidateEvalCache({ leaderboards: true, matrix: true });
      await loadMatrix(true);
      const skippedNote =
        uninstalledChecked.length > 0
          ? `（已跳过未导入的数据集：${uninstalledChecked
              .map((item) => item.name)
              .join("、")}）`
          : "";
      setNotice(
        `已提交 ${runBenchmarks.length} 个 Benchmark × ${requestTargets.length} 个 Agent（共 ${taskTotal} 个任务）${skippedNote}`
      );
      const listed = (await listActiveAgentEvalRuns()).filter(
        (run) => run.target?.kind !== "llm" && run.benchmark_id !== null
      );
      setActiveRuns(listed);
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "排行榜评估启动失败");
    } finally {
      setEvalRunBusy(false);
    }
  };

  const addCustomTarget = () => {
    try {
      const parsed: unknown = JSON.parse(customCommand || "[]");
      if (
        !Array.isArray(parsed) ||
        parsed.length === 0 ||
        !parsed.every((part) => typeof part === "string" && part.trim())
      ) {
        throw new Error("外部 Agent 命令必须是非空字符串 JSON 数组");
      }
      const targetId = customAgentId.trim();
      if (!targetId) throw new Error("外部 Agent ID 不能为空");
      const target: AgentEvalTargetPreset = {
        kind: "external",
        target_id: targetId,
        label: targetId,
        agent_id: targetId,
        command: parsed,
        env: {},
        available: true,
      };
      setTargets((current) => [
        ...current.filter((item) => item.target_id !== targetId),
        target,
      ]);
      setSelectedTargetKeys((current) =>
        new Set(current).add(`external:${targetId}:${targetId}`)
      );
      setError(null);
      setNotice(`已添加外部 Agent：${targetId}`);
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "外部 Agent 配置无效");
    }
  };

  return (
    <section className="space-y-5 p-6">
      <EvalTabs active="agent" />
      <div className="rounded-xl border border-border bg-surface p-4">
        <div className="flex flex-wrap items-end justify-between gap-3">
          <div>
            <h1 className="text-lg font-semibold">
              {mode === "benchmark" ? "任务评估" : "自定义评估集"}
            </h1>
            <p className="mt-1 text-sm text-text-secondary">
              {mode === "benchmark"
                ? "先选择标准 Benchmark，再选择 Agent，运行后查看评估结果。"
                : "创建自定义任务，选择 Agent 运行，并查看任务结果。"}
            </p>
          </div>
          {mode === "benchmark" && (
            <p className="text-sm text-text-secondary">
              {installedCount} / {benchmarks.length} 个评估集已导入
            </p>
          )}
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
            <h2 className="text-sm font-medium">1. 选择评估集</h2>
            {mode === "benchmark" && (
              <span className="text-xs text-text-secondary">
                已选 {checkedBenchmarks.length} · 可多选
              </span>
            )}
          </div>
          {mode === "benchmark" ? (
            <>
              <div className="mt-3 max-h-56 space-y-1 overflow-y-auto rounded-lg border border-border p-1">
                {benchmarks.map((benchmark) => (
                  <div
                    key={benchmark.id}
                    className={`flex w-full items-center gap-3 rounded-md px-2.5 py-2 ${
                      selectedBenchmark?.id === benchmark.id
                        ? "bg-sidebar"
                        : "hover:bg-sidebar/60"
                    }`}
                  >
                    <input
                      type="checkbox"
                      checked={selectedBenchmarkIds.has(benchmark.id)}
                      aria-label={`选择 ${benchmark.name}`}
                      onChange={() =>
                        setSelectedBenchmarkIds((current) => {
                          const next = new Set(current);
                          if (next.has(benchmark.id)) next.delete(benchmark.id);
                          else next.add(benchmark.id);
                          return next;
                        })
                      }
                      className="shrink-0"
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
                <div className="mt-3 space-y-2 text-sm">
                  {!selectedBenchmark.installed && (
                    <div className="rounded-lg border border-amber-300 bg-amber-50 px-3 py-2 text-xs text-amber-800">
                      <p>该评估集还没有任务数据，导入后才能运行。</p>
                      <p className="mt-1">
                        可以导入官方归一化 JSONL，或先安装一个示例任务验证流程。
                      </p>
                      {selectedBenchmark.id === "gaia" && (
                        <p className="mt-1">
                          也可加载公共镜像中的 GAIA 纯文本子集（validation 127 条 + test 230 条，不含图片/附件）。
                        </p>
                      )}
                    </div>
                  )}
                  <div className="flex flex-wrap items-center gap-3 text-xs">
                    <a
                      href={selectedBenchmark.source_url}
                      target="_blank"
                      rel="noreferrer"
                      className="underline"
                    >
                      官方来源
                    </a>
                    <label className="cursor-pointer rounded-lg border border-border px-3 py-1.5">
                      导入 EvalTask JSONL
                      <input
                        type="file"
                        accept=".jsonl,.json,text/plain"
                        className="hidden"
                        onChange={(event) => {
                          const file = event.target.files?.[0];
                          if (file) void handleImport(file);
                        }}
                      />
                    </label>
                    <label
                      className="cursor-pointer rounded-lg border border-border px-3 py-1.5"
                      title="导入官方 harness 跑出的成绩（JSON：{target_id, tasks:[{task_id, score}]} 或 {target_id, score, samples}），由该 benchmark 的官方计算规则折算为分数"
                    >
                      导入官方成绩 JSON
                      <input
                        type="file"
                        accept=".json,application/json"
                        className="hidden"
                        onChange={(event) => {
                          const file = event.target.files?.[0];
                          event.target.value = "";
                          if (file) void handleOfficialScoreImport(file);
                        }}
                      />
                    </label>
                    {!selectedBenchmark.installed && (
                      <button
                        type="button"
                        onClick={() => void handleInstallSample()}
                        disabled={busy}
                        className="rounded-lg border border-border px-3 py-1.5 hover:bg-sidebar disabled:opacity-40"
                      >
                        安装示例任务
                      </button>
                    )}
                    {selectedBenchmark.remote_dataset && (
                      <button
                        type="button"
                        onClick={() => void handleDownloadDataset()}
                        disabled={downloadBusy}
                        className="rounded-lg border border-border px-3 py-1.5 hover:bg-sidebar disabled:opacity-40"
                      >
                        {selectedBenchmark.installed ? "重新下载" : "下载"}{" "}
                        {selectedBenchmark.name} 官方数据
                        {selectedBenchmark.dataset_mode === "record"
                          ? "（仅记录）"
                          : ""}
                      </button>
                    )}
                  </div>
                  <div className="rounded-lg border border-border bg-sidebar/40 p-3">
                    <div className="flex flex-wrap items-center gap-3 text-xs">
                      <span className="font-medium">评估数据量</span>
                      <label className="flex items-center gap-1.5">
                        <input
                          type="radio"
                          name="eval-size"
                          checked={!runAllTasks}
                          onChange={() => setRunAllTasks(false)}
                        />
                        抽样
                        <input
                          value={limit}
                          onChange={(event) => {
                            setLimit(event.target.value);
                            setRunAllTasks(false);
                          }}
                          onFocus={() => setRunAllTasks(false)}
                          inputMode="numeric"
                          aria-label="评估任务条数"
                          className="w-16 rounded border border-border bg-surface px-2 py-1"
                        />
                        条
                      </label>
                      <label className="flex items-center gap-1.5">
                        <input
                          type="radio"
                          name="eval-size"
                          checked={runAllTasks}
                          disabled={!selectedBenchmark.task_count}
                          onChange={() => setRunAllTasks(true)}
                        />
                        全部（各评估集全量）
                      </label>
                      {plannedTaskTotal > 0 && (
                        <span className="text-text-secondary">
                          将运行 {plannedTaskTotal} 个任务（{runBenchmarks.length}{" "}
                          个评估集）× {selectedTargets.length} 个 Agent ={" "}
                          {plannedTaskTotal * selectedTargets.length} 次评估
                        </span>
                      )}
                      {selectedBenchmark.dataset_mode === "record" && (
                        <span className="rounded bg-sidebar px-1.5 py-0.5 text-[10px] text-text-secondary">
                          执行型：本服务只记录，通过率需官方 harness
                        </span>
                      )}
                    </div>
                    {selectedBenchmark.task_count > 0 &&
                      !runAllTasks &&
                      plannedTaskCount < selectedBenchmark.task_count && (
                        <p className="mt-1 text-[11px] text-text-secondary">
                          均匀抽样 {plannedTaskCount} 条（覆盖全部{" "}
                          {selectedBenchmark.task_count} 条的等距样本），其余{" "}
                          {selectedBenchmark.task_count - plannedTaskCount}{" "}
                          条本次跳过。
                        </p>
                      )}
                  </div>
                </div>
              )}
            </>
          ) : (
            <div className="mt-3 grid gap-3">
              <Input
                label="评估集名称（可选）"
                value={customName}
                onChange={setCustomName}
              />
              <label className="text-sm">
                任务指令
                <textarea
                  value={customInstruction}
                  onChange={(event) => setCustomInstruction(event.target.value)}
                  rows={5}
                  placeholder="输入要交给 Agent 完成的任务"
                  className="mt-1 w-full rounded-lg border border-border bg-surface px-3 py-2"
                />
              </label>
              <Input
                label="回复必须包含（可选）"
                value={customContains}
                onChange={setCustomContains}
              />
              <Link
                href="/eval?scope=advanced"
                className="text-xs text-text-secondary underline"
              >
                高级 Workspace、工具与终态断言配置
              </Link>
            </div>
          )}
        </div>

        <div className="rounded-xl border border-border bg-surface p-4">
          <div className="flex items-center justify-between gap-2">
            <h2 className="text-sm font-medium">2. 选择 Agent</h2>
            <div className="flex items-center gap-2 text-xs text-text-secondary">
              <label className="flex items-center gap-1">
                Agent 并发
                <select
                  value={agentConcurrency ?? ""}
                  disabled={settingsBusy || agentConcurrency === null}
                  onChange={(event) =>
                    void changeAgentConcurrency(Number(event.target.value))
                  }
                  className="rounded-lg border border-border bg-sidebar px-2 py-1 text-text"
                >
                  {Array.from(
                    new Set([
                      1, 2, 3, 4, 6, 8, 12, agentConcurrency ?? 2,
                    ])
                  )
                    .sort((a, b) => a - b)
                    .map((value) => (
                      <option key={value} value={String(value)}>
                        {value}
                      </option>
                    ))}
                </select>
              </label>
              <span>已选 {selectedTargets.length}</span>
            </div>
          </div>
          <div className="mt-3 space-y-2">
            {targets.map((target) => {
              const key = `${target.kind}:${target.target_id}:${target.agent_id ?? ""}`;
              return (
                <div
                  key={key}
                  className={`rounded-lg border border-border text-sm ${
                    target.available ? "" : "opacity-55"
                  }`}
                >
                  <label className="flex items-center gap-3 p-3">
                    <input
                      type="checkbox"
                      checked={selectedTargetKeys.has(key)}
                      disabled={!target.available}
                      onChange={() =>
                        setSelectedTargetKeys((current) => {
                          const next = new Set(current);
                          if (next.has(key)) next.delete(key);
                          else next.add(key);
                          return next;
                        })
                      }
                    />
                    <span className="min-w-0 flex-1">
                      <span className="block font-medium">{target.label}</span>
                      <span className="block text-xs text-text-secondary">
                        {target.kind === "opentalos"
                          ? "OpenTalos 原生 Agent"
                          : target.available
                            ? `外部 Agent · ${target.target_id}`
                            : `配置 ${target.env_name ?? "外部命令"} 后可用`}
                      </span>
                    </span>
                  </label>
                  {target.kind === "external" && (
                    <div className="flex flex-wrap items-center gap-1.5 border-t border-border px-3 py-2 text-[11px] text-text-secondary">
                      <span>每题超时</span>
                      <input
                        type="number"
                        min={1}
                        max={3600}
                        placeholder="任务默认"
                        value={
                          targetTimeoutDrafts[target.target_id] ??
                          (typeof target.timeout_seconds === "number"
                            ? String(target.timeout_seconds)
                            : "")
                        }
                        onChange={(event) =>
                          setTargetTimeoutDrafts((current) => ({
                            ...current,
                            [target.target_id]: event.target.value,
                          }))
                        }
                        aria-label={`${target.label} 每题超时秒数`}
                        className="w-20 rounded border border-border bg-surface px-1.5 py-0.5 text-text"
                      />
                      <span>秒</span>
                      <button
                        type="button"
                        disabled={settingsBusy || !target.available}
                        onClick={() =>
                          void saveTargetTimeout(target.target_id)
                        }
                        className="rounded border border-border px-1.5 py-0.5 hover:bg-sidebar disabled:opacity-50"
                      >
                        保存
                      </button>
                    </div>
                  )}
                </div>
              );
            })}
          </div>
          <details className="mt-3 rounded-lg border border-border p-3">
            <summary className="cursor-pointer text-sm font-medium">
              添加自定义外部 Agent
            </summary>
            <div className="mt-3 space-y-2">
              <Input
                label="Agent ID"
                value={customAgentId}
                onChange={setCustomAgentId}
              />
              <label className="block text-sm">
                命令 JSON
                <textarea
                  value={customCommand}
                  onChange={(event) => setCustomCommand(event.target.value)}
                  rows={3}
                  placeholder={'["codex", "exec", "{prompt}"]'}
                  className="mt-1 w-full rounded-lg border border-border bg-sidebar p-2 font-mono text-xs"
                />
              </label>
              <button
                type="button"
                onClick={addCustomTarget}
                className="rounded-lg border border-border px-3 py-1.5 text-xs"
              >
                添加并选中
              </button>
            </div>
          </details>
          {mode === "benchmark" && uninstalledChecked.length > 0 && (
            <p className="mt-2 rounded-lg border border-amber-200 bg-amber-50 px-3 py-2 text-xs text-amber-800">
              未导入数据集（不会参与运行评估）：
              {uninstalledChecked.map((item) => item.name).join("、")}
              ；请先在左侧导入数据集（公开数据集或手动导入）。
            </p>
          )}
          <button
            type="button"
            disabled={
              evalRunBusy ||
              (mode === "benchmark" &&
                (runBenchmarks.length === 0 ||
                  activeBenchmarkGroups.active.length > 0)) ||
              (mode === "custom" && !customInstruction.trim()) ||
              selectedTargets.length === 0
            }
            onClick={() => void handleRun()}
            className="mt-3 w-full rounded-lg bg-text px-4 py-2 text-sm font-medium text-white disabled:opacity-50"
          >
            {evalRunBusy ||
            (mode === "benchmark"
              ? activeBenchmarkGroups.active.length > 0
              : activeRunCount > 0)
              ? "评估中"
              : "运行评估"}
          </button>
          {mode === "benchmark" &&
            (evalRunBusy || activeBenchmarkGroups.active.length > 0) && (
              <div className="mt-3 space-y-1 rounded-lg border border-border bg-sidebar/50 px-3 py-2 text-xs text-text-secondary">
                <p>
                  正在评估：
                  <span className="font-medium text-text">
                    {evaluatingBenchmarkNames.length > 0
                      ? evaluatingBenchmarkNames.join("、")
                      : "—"}
                  </span>
                  {activeBenchmarkGroups.runningCount > 0
                    ? `（${activeBenchmarkGroups.runningCount} 条运行中）`
                    : ""}
                </p>
                <p>
                  未评估：
                  <span className="font-medium text-text">
                    {pendingBenchmarkNames.length > 0
                      ? pendingBenchmarkNames.join("、")
                      : "无"}
                  </span>
                  {activeBenchmarkGroups.queuedCount > 0
                    ? `（${activeBenchmarkGroups.queuedCount} 条排队）`
                    : ""}
                </p>
                <p>完成后分数矩阵会自动刷新。</p>
              </div>
            )}
          {mode === "custom" && activeRuns.length > 0 && (
            <div className="mt-3 rounded-lg border border-border bg-sidebar/50 p-3">
              <div className="flex items-center justify-between text-xs">
                <span className="font-medium">
                  {activeRunCount > 0 ? "评估进行中" : "评估已完成"}
                </span>
                <span className="tabular-nums text-text-secondary">
                  {activeRuns.length - activeRunCount} / {activeRuns.length}
                </span>
              </div>
              <div className="mt-2 h-1.5 overflow-hidden rounded-full bg-border">
                <div
                  className="h-full rounded-full bg-accent transition-all"
                  style={{
                    width: `${((activeRuns.length - activeRunCount) / activeRuns.length) * 100}%`,
                  }}
                />
              </div>
              <p className="mt-2 text-xs text-text-secondary">
                正在评估 {activeRunCount} 条 · 已完成 {activeRuns.length - activeRunCount} 条 · 总计 {activeRuns.length} 条
              </p>
            </div>
          )}
        </div>
      </div>

      <div className="rounded-xl border border-border bg-surface p-4">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div>
            <h2 className="text-sm font-medium">3. 评估结果</h2>
            <p className="mt-1 text-xs text-text-secondary">
              {mode === "benchmark"
                ? "自测结果与官方公开成绩按同一批 Benchmark 行对齐：行 = 勾选的评估集，列 = Agent。"
                : "自定义任务的运行状态与通过结果"}
            </p>
          </div>
          {mode === "benchmark" && (
            <span className="text-xs text-text-secondary">
              {checkedBenchmarks.length} 个评估集 · {selectedTargets.length} 个 Agent
            </span>
          )}
        </div>
        {mode === "benchmark" ? (
          <>
            <h3 className="mt-3 border-t border-border pt-3 text-xs font-medium text-text-secondary">
              我的评估结果（本服务实际运行）
            </h3>
            <p className="mt-0.5 text-[11px] text-text-secondary">
              本服务实际运行并按各 Benchmark 判分逻辑计算：行 = 勾选的 Benchmark，列 =
              勾选的 Agent；每个 Agent 的新一轮运行会覆盖该 Benchmark
              的历史任务结果，确保各 Agent 对比同一批最新样本。
            </p>
            <ScoreMatrix
              rows={localMatrixRows}
              targets={localMatrixTargets}
              selectedBenchmarkId={selectedBenchmarkId}
              onSelectBenchmark={setSelectedBenchmarkId}
              onInspectFailures={(row, target) =>
                void openFailureSamples(row, target)
              }
              emptyTitle="还没有评估结果"
              emptyHint="勾选评估集与 Agent 并点击“运行评估”，这里会生成你自己的评估矩阵。"
            />
            <details className="mt-5 border-t border-border pt-3">
              <summary className="cursor-pointer text-xs font-medium text-text-secondary">
                官方公开成绩（仅供参考，非本次评估结果）
              </summary>
              <p className="mt-1 text-[11px] text-text-secondary">
                Benchmark 方公开的官方成绩（来自公开榜单 / 官方
                harness），仅用于对照参考；可在上方“导入官方成绩 JSON”补充。
              </p>
              <ScoreMatrix
                rows={officialMatrixRows}
                targets={officialMatrixTargets}
                selectedBenchmarkId={selectedBenchmarkId}
                onSelectBenchmark={setSelectedBenchmarkId}
                emptyTitle="暂无官方成绩"
                emptyHint="当前勾选的 Benchmark 暂无官方公开成绩；在左侧选择对应 Benchmark 并导入官方成绩 JSON 后，会按相同 Benchmark 行对齐显示，便于与本地结果对比。"
              />
            </details>
          </>
                ) : customRuns.length === 0 ? (
          <p className="mt-4 text-sm text-text-secondary">
            尚无评估结果。填写自定义任务并运行后会显示在这里。
          </p>
        ) : (
          <div className="mt-3 overflow-x-auto">
            <table className="w-full min-w-[760px] text-left text-sm">
              <thead className="border-b border-border text-xs text-text-secondary">
                <tr>
                  <th className="py-2 pr-3">任务</th>
                  <th className="py-2 pr-3">Agent</th>
                  <th className="py-2 pr-3">状态</th>
                  <th className="py-2 pr-3">结果</th>
                  <th className="py-2 pr-3">耗时</th>
                  <th className="py-2" title="按最近运行时间倒序">
                    最近运行 ↓
                  </th>
                </tr>
              </thead>
              <tbody className="divide-y divide-border">
                {sortByTimeDesc(
                  customRuns,
                  (run) => run.ended_at ?? run.created_at
                ).map((run) => {
                  const report = run.result;
                  const passed = Boolean(
                    run.status === "completed" &&
                      report?.score.passed &&
                      report?.tool_score.passed &&
                      report?.final_state_score.passed
                  );
                  return (
                    <tr key={run.id}>
                      <td className="py-3 pr-3">{run.task_name}</td>
                      <td className="py-3 pr-3">
                        {run.target?.label ||
                          (run.target?.kind === "external"
                            ? run.target.target_id
                            : "OpenTalos")}
                      </td>
                      <td className="py-3 pr-3">{statusLabel(run.status)}</td>
                      <td
                        className={`py-3 pr-3 font-medium ${
                          passed ? "text-emerald-700" : "text-red-600"
                        }`}
                      >
                        {passed ? "通过" : "未通过"}
                      </td>
                      <td className="py-3">
                        {report
                          ? `${(report.result.latency_ms / 1000).toFixed(1)}s`
                          : "—"}
                      </td>
                      <td className="py-3 text-xs text-text-secondary">
                        {formatTime(run.ended_at ?? run.created_at)}
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        )}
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

export default function EvalPage() {
  return (
    <Suspense fallback={<PageSkeleton />}>
      <EvalScope />
    </Suspense>
  );
}

function GeneralEvalPage() {
  const [capabilities, setCapabilities] = useState<AgentEvalCapabilities | null>(
    null
  );
  const [tasks, setTasks] = useState<AgentEvalTaskRecord[] | null>(null);
  const [runs, setRuns] = useState<AgentEvalRunSummary[]>([]);
  const [selectedTaskIds, setSelectedTaskIds] = useState<Set<string>>(new Set());
  const [reports, setReports] = useState<Record<string, AgentEvalReport>>({});
  const [expandedRunId, setExpandedRunId] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [historyError, setHistoryError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [targets, setTargets] = useState<AgentEvalTargetPreset[]>([]);
  const [targetKind, setTargetKind] =
    useState<AgentEvalTarget["kind"]>("opentalos");
  const [targetId, setTargetId] = useState("opentalos");
  const [targetAgentId, setTargetAgentId] = useState("");
  const [targetCommand, setTargetCommand] = useState("[]");

  const [name, setName] = useState("");
  const [instruction, setInstruction] = useState("");
  const [contains, setContains] = useState("");
  const [notContains, setNotContains] = useState("");
  const [requiredTools, setRequiredTools] = useState("");
  const [forbiddenTools, setForbiddenTools] = useState("");
  const [maxCalls, setMaxCalls] = useState("");
  const [maxFailures, setMaxFailures] = useState("0");
  const [timeoutSeconds, setTimeoutSeconds] = useState("120");
  const [workspaceJson, setWorkspaceJson] = useState(EMPTY_WORKSPACE);
  const [finalStateJson, setFinalStateJson] = useState(EMPTY_FINAL_STATE);

  const loadAll = useCallback(async () => {
    setHistoryError(null);
    try {
      const [nextCapabilities, nextTasks, nextRuns, allTargets] =
        await Promise.all([
        getAgentEvalCapabilities(),
        listAgentEvalTasks(),
        listAgentEvalRuns(),
          listAgentEvalTargets(),
        ]);
      setCapabilities(nextCapabilities);
      setTasks(nextTasks);
      setRuns(nextRuns);
      setTargets(allTargets.filter((target) => target.kind !== "llm"));
      setSelectedTaskIds((current) =>
        current.size
          ? new Set(
              [...current].filter((id) =>
                nextTasks.some((item) => item.id === id)
              )
            )
          : new Set(nextTasks.map((item) => item.id))
      );
    } catch (reason) {
      setHistoryError(
        reason instanceof Error ? reason.message : "评测服务连接失败"
      );
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    let active = true;
    queueMicrotask(() => {
      if (active) void loadAll();
    });
    return () => {
      active = false;
    };
  }, [loadAll]);

  const activeRunCount = useMemo(
    () =>
      runs.filter((run) => run.status === "queued" || run.status === "running")
        .length,
    [runs]
  );

  useEffect(() => {
    if (!activeRunCount) return;
    const timer = window.setInterval(() => {
      void loadAll();
    }, 2000);
    return () => window.clearInterval(timer);
  }, [activeRunCount, loadAll]);

  const reloadRuns = async () => {
    try {
      setRuns(await listAgentEvalRuns());
    } catch (reason) {
      setHistoryError(
        reason instanceof Error ? reason.message : "评估记录加载失败"
      );
    }
  };

  const handleCreate = async () => {
    setBusy(true);
    setError(null);
    setNotice(null);
    try {
      const trimmedInstruction = instruction.trim();
      if (!trimmedInstruction) throw new Error("任务指令不能为空");
      const taskName = name.trim() || trimmedInstruction.slice(0, 32);
      const workspace = parseObject(workspaceJson, "Workspace 配置");
      const finalState = parseObject(finalStateJson, "终态断言");
      const task: AgentEvalTask = {
        schema_version: 1,
        id: `eval-${Date.now().toString(36)}`,
        name: taskName,
        description: "",
        turns: [{ content: trimmedInstruction }],
        agent_id: null,
        timeout_seconds: optionalNumber(timeoutSeconds) ?? 120,
        expected_reply: {
          contains: terms(contains),
          not_contains: terms(notContains),
          case_sensitive: false,
        },
        expected_tools: {
          required_tools: terms(requiredTools),
          forbidden_tools: terms(forbiddenTools),
          max_calls: optionalNumber(maxCalls),
          max_failures: optionalNumber(maxFailures),
        },
        workspace,
        final_state: finalState,
        metadata: { source: "web" },
      };
      const created = await createAgentEvalTask(task);
      setTasks((current) => [created, ...(current ?? [])]);
      setSelectedTaskIds((current) => new Set(current).add(created.id));
      setName("");
      setInstruction("");
      setContains("");
      setNotContains("");
      setRequiredTools("");
      setForbiddenTools("");
      setNotice(`用例已保存：${created.name}`);
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "保存用例失败");
    } finally {
      setBusy(false);
    }
  };

  const handleDelete = async (task: AgentEvalTaskRecord) => {
    if (!window.confirm("删除这个评测用例？")) return;
    setBusy(true);
    try {
      await deleteAgentEvalTask(task.id);
      setTasks((current) => current?.filter((item) => item.id !== task.id) ?? []);
      setSelectedTaskIds((current) => {
        const next = new Set(current);
        next.delete(task.id);
        return next;
      });
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "删除用例失败");
    } finally {
      setBusy(false);
    }
  };

  const handleRun = async () => {
    if (!selectedTaskIds.size) {
      setError("请至少选择一个用例");
      return;
    }
    setBusy(true);
    setError(null);
    setNotice(null);
    try {
      let command: string[] | null = null;
      if (targetKind === "external") {
        const parsed: unknown = JSON.parse(targetCommand || "[]");
        if (
          !Array.isArray(parsed) ||
          parsed.length === 0 ||
          !parsed.every((part) => typeof part === "string" && part.trim())
        ) {
          throw new Error("外部 Agent 命令必须是非空字符串 JSON 数组");
        }
        command = parsed;
      }
      const target: AgentEvalTarget = {
        kind: targetKind,
        target_id: targetKind === "opentalos" ? "opentalos" : targetId.trim(),
        label:
          targets.find((item) => item.target_id === targetId)?.label ??
          (targetKind === "opentalos" ? "OpenTalos" : targetId.trim()),
        agent_id: targetAgentId.trim() || null,
        command,
        env: {},
      };
      await Promise.all(
        [...selectedTaskIds].map((id) => createAgentEvalRun(id, target))
      );
      await reloadRuns();
      setNotice(`已提交 ${selectedTaskIds.size} 个评测任务`);
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "启动评估失败");
    } finally {
      setBusy(false);
    }
  };

  const toggleRun = async (run: AgentEvalRunSummary) => {
    if (expandedRunId === run.id) {
      setExpandedRunId(null);
      return;
    }
    setExpandedRunId(run.id);
    if (run.status !== "completed" || reports[run.id]) return;
    try {
      const report = await getAgentEvalReport(run.id);
      setReports((current) => ({ ...current, [run.id]: report }));
    } catch (reason) {
      setHistoryError(
        reason instanceof Error ? reason.message : "评测报告加载失败"
      );
    }
  };

  if (loading) return <PageSkeleton />;
  if (!tasks) {
    return (
      <section className="p-6">
        <ErrorState
          message={historyError ?? "评测服务不可用"}
          onRetry={() => void loadAll()}
        />
      </section>
    );
  }

  return (
    <section className="space-y-5 p-6">
      <EvalTabs active="agent" />
      <div className="rounded-xl border border-border bg-surface p-4">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <h1 className="text-lg font-semibold">自定义任务评估</h1>
            <p className="mt-1 text-sm text-text-secondary">
              通过独立 Inspect AI 评测服务执行真实 OpenTalos 任务。
            </p>
          </div>
          <div className="text-right text-xs text-text-secondary">
            <p>{AGENTEVAL_URL}</p>
            <p>
              Inspect AI {capabilities?.inspect_available ? "可用" : "未安装"} ·
              并发 {capabilities?.max_concurrency ?? "—"}
            </p>
          </div>
        </div>
        {historyError && (
          <div className="mt-3">
            <ErrorState message={historyError} onRetry={() => void loadAll()} />
          </div>
        )}
        {notice && (
          <p className="mt-3 rounded-lg bg-emerald-50 px-3 py-2 text-sm text-emerald-700">
            {notice}
          </p>
        )}
        {error && (
          <p className="mt-3 rounded-lg bg-red-50 px-3 py-2 text-sm text-red-700">
            {error}
          </p>
        )}
      </div>

      <div className="rounded-xl border border-border bg-surface p-4">
        <h2 className="text-sm font-medium">新建用例</h2>
        <div className="mt-3 grid gap-3 md:grid-cols-2">
          <Input label="用例名称" value={name} onChange={setName} />
          <Input
            label="超时秒数"
            value={timeoutSeconds}
            onChange={setTimeoutSeconds}
          />
          <label className="text-sm md:col-span-2">
            任务指令
            <textarea
              value={instruction}
              onChange={(event) => setInstruction(event.target.value)}
              rows={3}
              placeholder="使用 {workspace} 表示隔离工作区路径"
              className="mt-1 w-full rounded-lg border border-border bg-surface px-3 py-2"
            />
          </label>
          <Input
            label="回复必须包含（逗号或换行）"
            value={contains}
            onChange={setContains}
          />
          <Input
            label="回复禁止包含"
            value={notContains}
            onChange={setNotContains}
          />
          <Input
            label="必须调用的工具"
            value={requiredTools}
            onChange={setRequiredTools}
          />
          <Input
            label="禁止调用的工具"
            value={forbiddenTools}
            onChange={setForbiddenTools}
          />
          <Input
            label="最大工具调用数"
            value={maxCalls}
            onChange={setMaxCalls}
          />
          <Input
            label="最大工具失败数"
            value={maxFailures}
            onChange={setMaxFailures}
          />
        </div>
        <details className="mt-3 rounded-lg border border-border p-3">
          <summary className="cursor-pointer text-sm font-medium">
            Workspace 与终态断言 JSON
          </summary>
          <div className="mt-3 grid gap-3 lg:grid-cols-2">
            <label className="text-sm">
              Workspace fixtures
              <textarea
                value={workspaceJson}
                onChange={(event) => setWorkspaceJson(event.target.value)}
                rows={12}
                className="mt-1 w-full rounded-lg border border-border bg-sidebar p-3 font-mono text-xs"
              />
            </label>
            <label className="text-sm">
              Final state
              <textarea
                value={finalStateJson}
                onChange={(event) => setFinalStateJson(event.target.value)}
                rows={12}
                className="mt-1 w-full rounded-lg border border-border bg-sidebar p-3 font-mono text-xs"
              />
            </label>
          </div>
          <p className="mt-2 text-xs text-text-secondary">
            支持文件存在、内容、SHA-256，SQLite 只读查询，以及 loopback HTTP
            页面标题/正文断言。
          </p>
        </details>
        <button
          type="button"
          disabled={busy}
          onClick={() => void handleCreate()}
          className="mt-3 rounded-lg bg-text px-4 py-2 text-sm font-medium text-white disabled:opacity-50"
        >
          保存用例
        </button>
      </div>

      <div className="rounded-xl border border-border bg-surface p-4">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <h2 className="text-sm font-medium">评估目标</h2>
          <span className="text-xs text-text-secondary">
            两类目标共用 Inspect AI、workspace 与终态评分
          </span>
        </div>
        <div className="mt-3 grid gap-3 md:grid-cols-2">
          <label className="text-sm">
            目标类型
            <select
              value={targetKind}
              onChange={(event) => {
                const kind = event.target.value as AgentEvalTarget["kind"];
                setTargetKind(kind);
                if (kind === "opentalos") {
                  setTargetId("opentalos");
                  setTargetAgentId("");
                } else {
                  const firstAvailable = targets.find(
                    (item) => item.kind === "external" && item.available
                  );
                  setTargetId(firstAvailable?.target_id ?? "custom");
                  setTargetAgentId(firstAvailable?.agent_id ?? "custom");
                  setTargetCommand(
                    JSON.stringify(firstAvailable?.command ?? [], null, 2)
                  );
                }
              }}
              className="mt-1 w-full rounded-lg border border-border bg-surface px-3 py-2"
            >
              <option value="opentalos">OpenTalos</option>
              <option value="external">外部 Agent</option>
            </select>
          </label>
          {targetKind === "external" ? (
            <label className="text-sm">
              外部 Agent 预设
              <select
                value={targetId}
                onChange={(event) => {
                  const nextId = event.target.value;
                  const preset = targets.find(
                    (item) => item.target_id === nextId
                  );
                  setTargetId(nextId);
                  setTargetAgentId(preset?.agent_id ?? nextId);
                  setTargetCommand(
                    JSON.stringify(preset?.command ?? [], null, 2)
                  );
                }}
                className="mt-1 w-full rounded-lg border border-border bg-surface px-3 py-2"
              >
                {targets
                  .filter((item) => item.kind === "external")
                  .map((item) => (
                    <option key={item.target_id} value={item.target_id}>
                      {item.label}
                      {item.available ? "" : "（需配置命令）"}
                    </option>
                  ))}
                {!targets.some(
                  (item) => item.kind === "external" && item.target_id === "custom"
                ) && <option value="custom">自定义外部 Agent</option>}
              </select>
            </label>
          ) : (
            <Input
              label="OpenTalos Agent ID（可选）"
              value={targetAgentId}
              onChange={setTargetAgentId}
            />
          )}
          {targetKind === "external" && (
            <>
              <Input
                label="外部 Agent ID"
                value={targetAgentId}
                onChange={setTargetAgentId}
              />
              <label className="text-sm md:col-span-2">
                命令 JSON（支持 {"{prompt}"} 和 {"{workspace}"}；否则 Prompt
                从 stdin 传入）
                <textarea
                  value={targetCommand}
                  onChange={(event) => setTargetCommand(event.target.value)}
                  rows={4}
                  className="mt-1 w-full rounded-lg border border-border bg-sidebar p-3 font-mono text-xs"
                  placeholder={'["codex", "exec", "{prompt}"]'}
                />
              </label>
            </>
          )}
        </div>
      </div>

      <div className="rounded-xl border border-border bg-surface p-4">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <h2 className="text-sm font-medium">测试用例</h2>
          <span className="text-xs text-text-secondary">
            已选择 {selectedTaskIds.size} / {tasks.length}
          </span>
        </div>
        {tasks.length === 0 ? (
          <p className="mt-3 text-sm text-text-secondary">还没有测试用例。</p>
        ) : (
          <ul className="mt-3 divide-y divide-border">
            {tasks.map((record) => {
              const task = record.task;
              const hasWorkspace =
                task.workspace &&
                Object.values(task.workspace).some(
                  (value) => Array.isArray(value) && value.length > 0
                );
              const hasFinalState =
                task.final_state &&
                Object.values(task.final_state).some(
                  (value) => Array.isArray(value) && value.length > 0
                );
              return (
                <li
                  key={record.id}
                  className="flex items-start gap-3 py-3 text-sm"
                >
                  <input
                    type="checkbox"
                    checked={selectedTaskIds.has(record.id)}
                    onChange={() =>
                      setSelectedTaskIds((current) => {
                        const next = new Set(current);
                        if (next.has(record.id)) next.delete(record.id);
                        else next.add(record.id);
                        return next;
                      })
                    }
                    aria-label={`选择用例 ${record.name}`}
                    className="mt-1"
                  />
                  <div className="min-w-0 flex-1">
                    <p className="font-medium">{record.name}</p>
                    <p className="mt-1 line-clamp-2 text-text-secondary">
                      {task.turns.map((turn) => turn.content).join(" → ")}
                    </p>
                    <p className="mt-1 flex flex-wrap gap-1.5 text-xs text-text-secondary">
                      <span>{task.turns.length} 轮</span>
                      {hasWorkspace && <span>Workspace</span>}
                      {hasFinalState && <span>终态断言</span>}
                    </p>
                  </div>
                  <button
                    type="button"
                    onClick={() => void handleDelete(record)}
                    disabled={busy}
                    aria-label={`删除用例 ${record.name}`}
                    className="text-text-secondary hover:text-red-500"
                  >
                    <TrashIcon width={14} height={14} />
                  </button>
                </li>
              );
            })}
          </ul>
        )}
        <button
          type="button"
          disabled={busy || selectedTaskIds.size === 0}
          onClick={() => void handleRun()}
          className="mt-3 rounded-lg bg-text px-4 py-2 text-sm font-medium text-white disabled:opacity-50"
        >
          {busy ? "提交中…" : "运行所选用例"}
        </button>
      </div>

      <div className="rounded-xl border border-border bg-surface p-4">
        <h2 className="text-sm font-medium">评估记录</h2>
        {runs.length === 0 ? (
          <p className="mt-3 text-sm text-text-secondary">
            还没有评估记录，运行一次评估后会显示在这里。
          </p>
        ) : (
          <ul className="mt-3 space-y-2">
            {runs.map((run) => (
              <li key={run.id} className="rounded-lg border border-border">
                <button
                  type="button"
                  onClick={() => void toggleRun(run)}
                  className="flex w-full flex-wrap items-center gap-2 px-3 py-2 text-left text-sm"
                >
                  <span className="min-w-0 flex-1 truncate font-medium">
                    {run.task_name}
                  </span>
                  <span
                    className={`rounded-full px-2 py-0.5 text-xs ${
                      run.status === "failed"
                        ? "bg-red-500/10 text-red-700"
                        : run.status === "completed"
                          ? "bg-emerald-500/10 text-emerald-700"
                          : "bg-amber-500/10 text-amber-700"
                    }`}
                  >
                    {statusLabel(run.status)}
                  </span>
                  <span className="text-xs text-text-secondary">
                    {run.target?.label ||
                      (run.target?.kind === "external"
                        ? run.target.target_id
                        : "OpenTalos")}{" "}
                    · {formatTime(run.created_at)}
                  </span>
                </button>
                {run.error && (
                  <p className="border-t border-border px-3 py-2 text-xs text-red-600">
                    {run.error}
                  </p>
                )}
                {expandedRunId === run.id && reports[run.id] && (
                  <ReportView report={reports[run.id]} />
                )}
                {expandedRunId === run.id && !reports[run.id] && (
                  <p className="border-t border-border px-3 py-3 text-xs text-text-secondary">
                    正在加载报告或任务尚未完成。
                  </p>
                )}
              </li>
            ))}
          </ul>
        )}
      </div>
    </section>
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
        className="mt-1 w-full rounded-lg border border-border bg-surface px-3 py-2"
      />
    </label>
  );
}
