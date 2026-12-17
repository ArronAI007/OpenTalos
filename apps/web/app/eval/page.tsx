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
  deleteAgentEvalLeaderboardEntry,
  deleteAgentEvalOfficialScore,
  deleteAgentEvalTask,
  getAgentEvalCapabilities,
  getAgentEvalFailures,
  getAgentEvalReport,
  importAgentEvalOfficialScores,
  importBenchmarkDataset,
  installAgentEvalBenchmarkTasks,
  listAgentEvalRuns,
  listAgentEvalTasks,
  listAgentEvalTargets,
  type AgentEvalBenchmark,
  type AgentEvalCapabilities,
  type AgentEvalFailure,
  type AgentEvalFailureReport,
  type AgentEvalLeaderboardEntry,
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
  sortByRecentRun,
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
  cachedEvalLeaderboard,
  cachedEvalMatrix,
  cachedEvalTargets,
  invalidateEvalCache,
  peekEvalBenchmarks,
  peekEvalLeaderboard,
  peekEvalMatrix,
  peekEvalTargets,
} from "@/lib/eval-cache";
import {
  matrixRowsWithCells,
  matrixTargetsBySource,
} from "@/lib/eval-matrix";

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

function FailureBreakdown({ entry }: { entry: AgentEvalLeaderboardEntry }) {
  const timeouts = entry.timeouts ?? 0;
  const incorrect = entry.incorrect ?? 0;
  const errors = entry.errors ?? 0;
  if (!timeouts && !incorrect && !errors) return <>—</>;
  return (
    <span className="flex flex-wrap gap-1 text-[10px]">
      {timeouts > 0 && (
        <span
          className="rounded bg-amber-500/15 px-1.5 py-0.5 text-amber-700"
          title="超出任务预算被终止：再给时间可能就能答对"
        >
          超时 {timeouts}
        </span>
      )}
      {incorrect > 0 && (
        <span
          className="rounded bg-red-500/10 px-1.5 py-0.5 text-red-700"
          title="预算内完成，但答案不对"
        >
          答错 {incorrect}
        </span>
      )}
      {errors > 0 && (
        <span
          className="rounded bg-sidebar px-1.5 py-0.5 text-text-secondary"
          title="运行崩溃或无法启动"
        >
          错误 {errors}
        </span>
      )}
    </span>
  );
}

function FailureKindBadge({ failure }: { failure: AgentEvalFailure }) {
  const tone =
    failure.kind === "timeout"
      ? "bg-amber-500/15 text-amber-700"
      : failure.kind === "error"
        ? "bg-sidebar text-text-secondary"
        : "bg-red-500/10 text-red-700";
  return (
    <span className={`shrink-0 rounded px-1.5 py-0.5 text-[10px] ${tone}`}>
      {failure.kind_label || "失败"}
    </span>
  );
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
  const [leaderboard, setLeaderboard] = useState<AgentEvalLeaderboardEntry[]>(
    () => peekEvalLeaderboard(selectedBenchmarkId) ?? []
  );
  const [matrix, setMatrix] = useState<AgentEvalScoreMatrix | null>(() =>
    peekEvalMatrix("agent")
  );
  const [failureEntry, setFailureEntry] =
    useState<AgentEvalLeaderboardEntry | null>(null);
  const [failures, setFailures] = useState<AgentEvalFailure[]>([]);
  const [failureSummary, setFailureSummary] =
    useState<AgentEvalFailureReport["summary"] | null>(null);
  const [failureBusy, setFailureBusy] = useState(false);
  const [showSelectedOnly, setShowSelectedOnly] = useState(false);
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
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  // Selection survives a sidebar switch, so it is written back on change.
  useEffect(() => {
    if (selectedBenchmarkId) {
      writeStoredString(BENCHMARK_STORAGE_KEY, selectedBenchmarkId);
    }
  }, [selectedBenchmarkId]);

  useEffect(() => {
    if (selectedTargetKeys.size) {
      writeStoredString(TARGETS_STORAGE_KEY, [...selectedTargetKeys].join(","));
    }
  }, [selectedTargetKeys]);

  useEffect(() => {
    if (limit.trim()) writeStoredString(EVAL_LIMIT_STORAGE_KEY, limit.trim());
  }, [limit]);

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
    if (!benchmarkId) {
      setLeaderboard([]);
      void loadMatrix(force);
      return;
    }
    setLeaderboard(await cachedEvalLeaderboard(benchmarkId, force));
    void loadMatrix(force);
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

  // In-flight runs never appear in the leaderboard (the API only aggregates
  // finished runs), so the result section lists them explicitly. Without this
  // the batch looks lost after switching sections and coming back.
  const inFlightRuns = useMemo(
    () =>
      activeRuns.filter(
        (run) =>
          isActiveRun(run) &&
          (mode === "benchmark"
            ? run.benchmark_id === selectedBenchmarkId
            : run.benchmark_id === null)
      ),
    [activeRuns, mode, selectedBenchmarkId]
  );

  // Runs continue inside the evaluation service while this page is unmounted
  // (the sidebar switched sections and came back, or the tab was reloaded), so
  // in-flight runs are re-discovered from the server on every tick instead of
  // being kept only in local state.
  const inFlightRunIds = useRef<Set<string>>(new Set());

  const syncRuns = useCallback(async () => {
    const runs = await listAgentEvalRuns();
    const inFlight = runs.filter(isActiveRun);
    const settled = batchSettled(inFlightRunIds.current, inFlight);
    inFlightRunIds.current = new Set(inFlight.map((run) => run.id));
    setActiveRuns((current) => mergeActiveRuns(current, runs));
    if (settled) {
      if (mode === "benchmark") {
        invalidateEvalCache({ leaderboards: true, matrix: true });
        await refreshLeaderboard(selectedBenchmarkId);
      } else {
        await refreshCustomRuns();
      }
    }
  }, [mode, refreshCustomRuns, refreshLeaderboard, selectedBenchmarkId]);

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
    const timer = window.setInterval(tick, activeRunCount ? 2500 : 10000);
    // A backgrounded tab throttles timers; resync as soon as it is visible.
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
  const selectedTargetKeysSet = new Set(
    selectedTargets.map(
      (target) => `${target.kind}:${target.target_id}:${target.agent_id ?? ""}`
    )
  );
  const matrixSplit = matrixTargetsBySource(matrix?.targets ?? []);
  const officialMatrixTargets = matrixSplit.official;
  const officialMatrixRows = matrixRowsWithCells(
    matrix?.benchmarks ?? [],
    officialMatrixTargets
  );
  const localMatrixTargets = matrixSplit.local;
  const localMatrixRows = matrixRowsWithCells(
    matrix?.benchmarks ?? [],
    localMatrixTargets
  );
  const visibleLeaderboard = sortByRecentRun(
    showSelectedOnly
      ? leaderboard.filter(
          (entry) =>
            entry.source === "official" ||
            selectedTargetKeysSet.has(
              `${entry.target.kind}:${entry.target.target_id}:${entry.target.agent_id ?? ""}`
            )
        )
      : leaderboard
  );
  const installedCount = benchmarks.filter((item) => item.installed).length;

  // How many tasks of the selected benchmark this run will evaluate.
  const plannedTaskCount = (() => {
    const available = selectedBenchmark?.task_count ?? 0;
    if (runAllTasks) return available;
    const requested = Number(limit);
    if (!Number.isFinite(requested) || requested < 1) return available || 1;
    const clamped = Math.floor(requested);
    return available ? Math.min(clamped, available) : clamped;
  })();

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

  const handleDeleteResult = async (entry: AgentEvalLeaderboardEntry) => {
    if (!selectedBenchmark) return;
    const isOfficial = entry.source === "official";
    const promptText = isOfficial
      ? "删除该目标在此评估集的官方成绩？"
      : "删除该 Agent 在此评估集的所有评估结果？";
    if (!window.confirm(promptText)) return;
    setBusy(true);
    setError(null);
    setNotice(null);
    try {
      if (isOfficial) {
        await deleteAgentEvalOfficialScore(
          selectedBenchmark.id,
          entry.target.target_id
        );
        invalidateEvalCache({ leaderboards: true, matrix: true });
        await refreshLeaderboard(selectedBenchmark.id);
        setNotice("已删除官方成绩");
        return;
      }
      const deleted = await deleteAgentEvalLeaderboardEntry(
        selectedBenchmark.id,
        entry.target
      );
      setLeaderboard((current) =>
        current.filter(
          (item) =>
            !(
              item.target.kind === entry.target.kind &&
              item.target.target_id === entry.target.target_id &&
              (item.target.agent_id ?? "") === (entry.target.agent_id ?? "")
            )
        )
      );
      setNotice(`已删除 ${deleted} 条评估结果`);
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "删除评估结果失败");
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

  const openFailures = async (entry: AgentEvalLeaderboardEntry) => {
    if (!selectedBenchmark) return;
    setFailureEntry(entry);
    setFailures([]);
    setFailureSummary(null);
    setFailureBusy(true);
    try {
      const report = await getAgentEvalFailures(
        selectedBenchmark.id,
        entry.target
      );
      setFailures(report.failures);
      setFailureSummary(report.summary);
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "失败原因加载失败");
    } finally {
      setFailureBusy(false);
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
          id: `custom-${Date.now().toString(36)}`,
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
      if (!selectedBenchmark?.installed) {
        throw new Error("请先导入该 Benchmark 的官方归一化任务");
      }
      const response = await createAgentEvalBenchmarkRuns(
        selectedBenchmark.id,
        requestTargets,
        plannedTaskCount
      );
      invalidateEvalCache({ leaderboards: true, matrix: true });
      setActiveRuns(response.runs);
      setNotice(
        `已提交 ${response.task_count} 个任务 × ${response.target_count} 个 Agent`
      );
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
          <h2 className="text-sm font-medium">1. 选择评估集</h2>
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
                        全部 {selectedBenchmark.task_count} 条
                      </label>
                      {selectedBenchmark.task_count > 0 && (
                        <span className="text-text-secondary">
                          将运行 {plannedTaskCount} 个任务 ×{" "}
                          {selectedTargets.length} 个 Agent ={" "}
                          {plannedTaskCount * selectedTargets.length} 次评估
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
          <div className="flex items-center justify-between">
            <h2 className="text-sm font-medium">2. 选择 Agent</h2>
            <span className="text-xs text-text-secondary">
              已选 {selectedTargets.length}
            </span>
          </div>
          <div className="mt-3 space-y-2">
            {targets.map((target) => {
              const key = `${target.kind}:${target.target_id}:${target.agent_id ?? ""}`;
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
          <button
            type="button"
            disabled={
              evalRunBusy ||
              (mode === "benchmark" && !selectedBenchmark?.installed) ||
              (mode === "custom" && !customInstruction.trim()) ||
              selectedTargets.length === 0
            }
            onClick={() => void handleRun()}
            className="mt-3 w-full rounded-lg bg-text px-4 py-2 text-sm font-medium text-white disabled:opacity-50"
          >
            {evalRunBusy ? "提交中…" : "运行评估"}
          </button>
          {activeRuns.length > 0 && (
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
                ? `${selectedBenchmark?.name ?? "Benchmark"} · 按最近运行时间倒序 · 每个 Agent 仅采用每个任务的最新一次结果 · 历史结果默认永久保留`
                : "自定义任务的运行状态与通过结果"}
            </p>
          </div>
          {mode === "benchmark" && selectedBenchmark && (
            <div className="flex flex-wrap items-center gap-3 text-xs text-text-secondary">
              <label className="flex items-center gap-1.5">
                <input
                  type="checkbox"
                  checked={showSelectedOnly}
                  onChange={(event) => setShowSelectedOnly(event.target.checked)}
                />
                仅显示已选 Agent
              </label>
              <span>{selectedBenchmark.task_count} 个可用任务</span>
            </div>
          )}
        </div>
        {mode === "benchmark" && (
          <div className="mt-3 border-t border-border pt-3">
            <h3 className="text-xs font-medium text-text-secondary">
              官方成绩（公开榜单 / 官方 harness）
            </h3>
            <p className="mt-0.5 text-[11px] text-text-secondary">
              官方发布的评测分数；可在上方“导入官方成绩 JSON”补充。
            </p>
            <ScoreMatrix
              rows={officialMatrixRows}
              targets={officialMatrixTargets}
              selectedBenchmarkId={selectedBenchmarkId}
              onSelectBenchmark={setSelectedBenchmarkId}
              emptyTitle="暂无官方成绩"
              emptyHint="导入官方成绩 JSON 后会在这里显示 Agent 类评估集的官方分数（大模型发布成绩在大模型评估标签展示）。"
            />
            <h3 className="mt-5 border-t border-border pt-3 text-xs font-medium text-text-secondary">
              我的评估结果（本服务运行）
            </h3>
            <p className="mt-0.5 text-[11px] text-text-secondary">
              本服务运行并判分的本地评估结果（每个任务取最新结果）。
            </p>
            <ScoreMatrix
              rows={localMatrixRows}
              targets={localMatrixTargets}
              selectedBenchmarkId={selectedBenchmarkId}
              onSelectBenchmark={setSelectedBenchmarkId}
            />
            <div className="mt-5 border-t border-border pt-3">
              <h3 className="text-xs font-medium text-text-secondary">
                所选 Benchmark 明细：{selectedBenchmark?.name ?? "—"}
              </h3>
            </div>
          </div>
        )}
        {mode === "benchmark" && inFlightRuns.length > 0 && (
          <div className="mt-3 rounded-lg border border-border bg-sidebar/40 p-3">
            <p className="text-xs text-text-secondary">
              进行中的运行 {inFlightRuns.length} 条 · 完成后会并入下方结果表
            </p>
            <ul className="mt-2 space-y-1">
              {inFlightRuns.slice(0, 12).map((run) => (
                <li
                  key={run.id}
                  className="flex flex-wrap items-center gap-2 text-xs"
                >
                  <span className="min-w-0 flex-1 truncate">
                    {run.task_name || run.task_id}
                  </span>
                  <span className="text-text-secondary">
                    {run.target?.label ||
                      (run.target?.kind === "external"
                        ? run.target.target_id
                        : "OpenTalos")}
                  </span>
                  <span className="rounded bg-amber-500/15 px-1.5 py-0.5 text-[10px] text-amber-700">
                    {run.status === "running" ? "进行中" : "排队中"}
                  </span>
                </li>
              ))}
              {inFlightRuns.length > 12 && (
                <li className="text-xs text-text-secondary">
                  …另有 {inFlightRuns.length - 12} 条排队中
                </li>
              )}
            </ul>
          </div>
        )}
        {mode === "benchmark" && visibleLeaderboard.length === 0 ? (
          <p className="mt-4 text-sm text-text-secondary">
            尚无排行榜成绩。导入任务并运行至少一个 Agent 后会显示排名。
          </p>
        ) : mode === "benchmark" ? (
          <div className="mt-3 overflow-x-auto">
            <table className="w-full min-w-[880px] text-left text-sm">
              <thead className="border-b border-border text-xs text-text-secondary">
                <tr>
                  <th className="py-2 pr-2" title="按分数排名">
                    排名
                  </th>
                  <th className="py-2 pr-3">Agent</th>
                  <th
                    className="py-2 pr-3"
                    title="与业界排行榜一致：按该 Benchmark 的官方指标给出 0-100 分"
                  >
                    分数
                    <span className="ml-1 font-normal">
                      ({selectedBenchmark?.metric ?? "Pass rate"}, %)
                    </span>
                  </th>
                  <th className="py-2 pr-3" title="本评估集下的运行条数">
                    条数
                  </th>
                  <th className="py-2 pr-3">通过 / 失败</th>
                  <th className="py-2 pr-3">平均耗时</th>
                  <th className="py-2 pr-3">Token</th>
                  <th className="py-2 pr-3" title="按最近运行时间倒序">
                    最近运行 ↓
                  </th>
                  <th className="sticky right-0 border-l border-border bg-surface py-2 pl-2 pr-1 text-right">
                    操作
                  </th>
                </tr>
              </thead>
              <tbody className="divide-y divide-border">
                {visibleLeaderboard.map((entry) => (
                  <tr key={`${entry.target.kind}:${entry.target.target_id}:${entry.target.agent_id ?? ""}`}>
                    <td className="py-3 pr-2 font-mono">#{entry.rank}</td>
                    <td className="py-3 pr-3">
                      <p className="flex flex-wrap items-center gap-1.5 font-medium">
                        {entry.target.label || entry.target.target_id}
                        {entry.source === "official" && (
                          <span className="rounded bg-indigo-500/10 px-1.5 py-0.5 text-[10px] font-normal text-indigo-700">
                            官方
                          </span>
                        )}
                        {entry.source !== "official" &&
                          !selectedTargetKeysSet.has(
                            `${entry.target.kind}:${entry.target.target_id}:${entry.target.agent_id ?? ""}`
                          ) && (
                            <span className="rounded bg-sidebar px-1.5 py-0.5 text-[10px] font-normal text-text-secondary">
                              历史
                            </span>
                          )}
                      </p>
                      <p className="text-xs text-text-secondary">
                        {entry.source === "official"
                          ? [entry.official?.agent, entry.official?.harness]
                              .filter(Boolean)
                              .join(" · ") || "官方 harness 成绩"
                          : entry.target.kind === "opentalos"
                            ? "OpenTalos"
                            : "External Agent"}
                      </p>
                    </td>
                    <td className="py-3 pr-3">
                      {typeof entry.score === "number" ? (
                        <p className="text-base font-semibold tabular-nums">
                          {entry.score.toFixed(2)}
                        </p>
                      ) : (
                        <span className="text-text-secondary">—</span>
                      )}
                    </td>
                    <td className="py-3 pr-3 tabular-nums">{entry.runs}</td>
                    <td className="py-3 pr-3">
                      {entry.passed === null || entry.failed === null ? (
                        <span className="text-text-secondary">—</span>
                      ) : (entry.scored ?? entry.passed + entry.failed) > 0 ? (
                        <div className="flex items-baseline gap-1 tabular-nums">
                          <span className="font-medium text-emerald-700">
                            {entry.passed}
                          </span>
                          <span className="text-text-secondary">/</span>
                          <span
                            className={
                              entry.failed > 0
                                ? "font-medium text-red-600"
                                : "text-text-secondary"
                            }
                          >
                            {entry.failed}
                          </span>
                        </div>
                      ) : (
                        <span className="text-text-secondary">—</span>
                      )}
                      {(entry.recorded ?? 0) > 0 && (
                        <p className="mt-1 text-[10px] text-text-secondary">
                          {entry.scored > 0
                            ? `另有 ${entry.recorded} 条仅记录（未计入分数）`
                            : `仅记录 ${entry.recorded} 条 · 分数需官方 harness`}
                        </p>
                      )}
                      {(entry.failed ?? 0) > 0 && (
                        <div className="mt-1 flex flex-wrap items-center gap-1">
                          <FailureBreakdown entry={entry} />
                          <button
                            type="button"
                            onClick={() => void openFailures(entry)}
                            className="rounded border border-border px-1.5 py-0.5 text-[10px] text-text-secondary hover:bg-sidebar"
                          >
                            查看 {entry.failed} 条
                          </button>
                        </div>
                      )}
                    </td>
                    <td className="py-3 pr-3">
                      {typeof entry.avg_latency_ms === "number"
                        ? `${(entry.avg_latency_ms / 1000).toFixed(1)}s`
                        : "—"}
                    </td>
                    <td className="py-3 pr-3">
                      {typeof entry.total_tokens === "number"
                        ? entry.total_tokens.toLocaleString()
                        : "—"}
                    </td>
                    <td className="py-3 pr-3 text-xs text-text-secondary">
                      {formatTime(entry.last_run_at)}
                    </td>
                    <td className="sticky right-0 border-l border-border bg-surface py-3 pl-2 pr-1 text-right">
                      <button
                        type="button"
                        onClick={() => void handleDeleteResult(entry)}
                        disabled={busy}
                        aria-label="删除评估结果"
                        title="删除评估结果"
                        className="rounded-md p-1.5 text-text-secondary hover:bg-sidebar hover:text-red-600 disabled:opacity-40"
                      >
                        <TrashIcon width={14} height={14} />
                      </button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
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
      {failureEntry && (
        <div className="fixed inset-0 z-50 flex items-center justify-center px-4">
          <div
            className="absolute inset-0 bg-black/50"
            onClick={() => setFailureEntry(null)}
            aria-hidden="true"
          />
          <div
            role="dialog"
            aria-modal="true"
            aria-label="失败原因"
            className="relative z-10 flex max-h-[80vh] w-full max-w-2xl flex-col rounded-2xl bg-surface p-4 shadow-2xl"
          >
            <div className="flex items-center justify-between gap-3">
              <div>
                <h2 className="text-sm font-semibold">失败原因</h2>
                <p className="mt-0.5 text-xs text-text-secondary">
                  {failureEntry.target.label || failureEntry.target.target_id} ·{" "}
                  {selectedBenchmark?.name}
                </p>
              </div>
              <button
                type="button"
                onClick={() => setFailureEntry(null)}
                aria-label="关闭"
                className="rounded-lg px-2 py-1 text-sm text-text-secondary hover:bg-sidebar"
              >
                ✕
              </button>
            </div>
            <div className="mt-3 min-h-0 flex-1 space-y-2 overflow-y-auto">
              {failureBusy && <p className="py-6 text-center text-sm text-text-secondary">加载中…</p>}
              {!failureBusy && failureSummary && failureSummary.total > 0 && (
                <div className="flex flex-wrap items-center gap-1.5 rounded-lg bg-sidebar/60 p-2 text-[11px] text-text-secondary">
                  <span className="rounded bg-amber-500/15 px-1.5 py-0.5 text-amber-700">
                    超时 {failureSummary.timeouts}
                  </span>
                  <span className="rounded bg-red-500/10 px-1.5 py-0.5 text-red-700">
                    答错 {failureSummary.incorrect}
                  </span>
                  {failureSummary.errors > 0 && (
                    <span className="rounded bg-surface px-1.5 py-0.5">
                      错误 {failureSummary.errors}
                    </span>
                  )}
                  {failureSummary.unverified > 0 && (
                    <span className="rounded bg-surface px-1.5 py-0.5">
                      未查证 {failureSummary.unverified}
                    </span>
                  )}
                  <span className="ml-auto">
                    失败耗时均值 {(failureSummary.avg_latency_ms / 1000).toFixed(1)}s
                    {failureSummary.timeouts > 0 ? "（含超时截断）" : ""}
                  </span>
                </div>
              )}
              {!failureBusy && failures.length === 0 && (
                <p className="py-6 text-center text-sm text-text-secondary">没有失败案例。</p>
              )}
              {failures.map((failure) => (
                <div key={failure.task_id} className="rounded-lg border border-border p-3 text-sm">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <p className="min-w-0 truncate font-medium">
                      {failure.task_name || failure.task_id}
                    </p>
                    <span className="flex shrink-0 items-center gap-1">
                      <FailureKindBadge failure={failure} />
                      <span className="rounded bg-sidebar px-1.5 py-0.5 text-[10px] text-text-secondary">
                        {failure.status}
                      </span>
                    </span>
                  </div>
                  <p className="mt-1 text-xs text-red-600">{failure.reason}</p>
                  <p className="mt-1 text-[10px] text-text-secondary">
                    {typeof failure.latency_ms === "number"
                      ? `耗时 ${(failure.latency_ms / 1000).toFixed(1)}s`
                      : "耗时 —"}
                    {failure.timeout_seconds
                      ? ` / 预算 ${failure.timeout_seconds}s`
                      : ""}
                    {failure.verification_missing ? " · 未使用工具查证" : ""}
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
                  {failure.reply && (
                    <details className="mt-2">
                      <summary className="cursor-pointer text-xs text-text-secondary">
                        {failure.timed_out ? "查看超时前输出" : "查看回复"}
                      </summary>
                      <pre className="mt-1 max-h-40 overflow-auto whitespace-pre-wrap rounded bg-sidebar p-2 text-[11px]">
                        {failure.reply}
                      </pre>
                    </details>
                  )}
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
