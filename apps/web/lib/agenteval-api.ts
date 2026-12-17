export const AGENTEVAL_URL =
  process.env.NEXT_PUBLIC_AGENTEVAL_URL || "http://localhost:8440";

export type AgentEvalRunStatus =
  | "queued"
  | "running"
  | "completed"
  | "failed";

export interface AgentEvalTask {
  schema_version: 1;
  id: string;
  name: string;
  description: string;
  turns: Array<{ content: string }>;
  agent_id: string | null;
  timeout_seconds: number;
  expected_reply: {
    contains: string[];
    not_contains: string[];
    case_sensitive: boolean;
  };
  expected_tools: {
    required_tools: string[];
    forbidden_tools: string[];
    max_calls: number | null;
    max_failures: number | null;
  };
  workspace: Record<string, unknown>;
  final_state: Record<string, unknown>;
  metadata: Record<string, unknown>;
}

export interface AgentEvalTaskRecord {
  id: string;
  name: string;
  task: AgentEvalTask;
  created_at: string;
  updated_at: string;
}

export type AgentEvalTargetKind = "opentalos" | "external" | "llm";

export type AgentEvalLlmProvider = "openai-compatible" | "anthropic";

export interface AgentEvalCapabilities {
  schema_version: number;
  adapter: string;
  base_url: string;
  inspect_available: boolean;
  max_concurrency: number;
  llm_concurrency?: number;
  target_timeouts?: Record<string, number>;
  target_kinds: AgentEvalTargetKind[];
  benchmark_count: number;
}

export interface AgentEvalTarget {
  kind: AgentEvalTargetKind;
  target_id: string;
  label?: string | null;
  agent_id?: string | null;
  command?: string[] | null;
  env?: Record<string, string>;
  /** Per-target wall clock override; null keeps the task budget. */
  timeout_seconds?: number | null;
  /** Pure-LLM targets (kind === "llm"): direct chat-completions call. */
  provider?: AgentEvalLlmProvider | null;
  model?: string | null;
  base_url?: string | null;
  /** Name of the env var holding the API key; the key is never sent back. */
  api_key_env?: string | null;
  temperature?: number | null;
  max_tokens?: number | null;
  system_prompt?: string | null;
}

export interface AgentEvalTargetPreset extends AgentEvalTarget {
  available: boolean;
  env_name?: string;
  /** Why an LLM preset is unavailable (missing model or API key). */
  reason?: string | null;
}

export interface AgentEvalBenchmark {
  id: string;
  name: string;
  category: string;
  description: string;
  source_url: string;
  official_variants: string[];
  environment: string;
  scoring: string;
  install_hint: string;
  /** Headline metric name, e.g. "Acc" or "pass@1". */
  metric: string | null;
  /** How per-task results become the 0-100 score. */
  score_rule?: "accuracy" | "task_ratio" | "micro_average" | "pass_at_k";
  /** Human-readable official scoring method. */
  score_method?: string | null;
  /** Public dataset the service can download on demand, null when local only. */
  remote_dataset: string | null;
  /** True for model-release leaderboard suites (Terminal-Bench, SWE-sweep, ...). */
  model_leaderboard?: boolean;
  /** "scored" = our scorer decides, "record" = the official harness decides. */
  dataset_mode: "scored" | "record" | null;
  dataset_label: string | null;
  dataset_license: string | null;
  dataset_note: string;
  target_kinds: AgentEvalTargetKind[];
  installed: boolean;
  task_count: number;
  tasks_path: string;
  adapter_env: string;
}

export interface AgentEvalLeaderboardEntry {
  rank: number;
  benchmark_id?: string;
  benchmark_name?: string;
  target: AgentEvalTarget;
  runs: number;
  /** Runs this service can grade (passed + failed); excludes recorded. */
  scored: number;
  passed: number | null;
  failed: number | null;
  /** "runs" = graded by this service, "official" = imported harness score. */
  source?: "runs" | "official";
  /** Present for official-score rows: harness metadata + aggregation details. */
  official?: {
    target_id?: string;
    agent?: string | null;
    harness?: string | null;
    source?: string | null;
    method?: string | null;
    samples?: number | null;
    details?: Record<string, unknown>;
  };
  /** Industry-style score: 0-100 percentage points (null with no scored run). */
  score: number | null;
  /** Headline metric of the benchmark, e.g. "Acc" or "pass@1". */
  metric?: string;
  metric_unit?: string;
  /** Execution-type runs that were recorded but not graded by this service. */
  recorded: number;
  /** Failures caused by the clock, not by the answer. */
  timeouts: number;
  /** Runs that finished but produced a wrong answer. */
  incorrect: number;
  /** Runs that crashed or could not start. */
  errors: number;
  pass_rate: number;
  timeout_rate: number;
  avg_latency_ms: number | null;
  total_tokens: number | null;
  last_run_at: string | null;
}

export type AgentEvalFailureKind = "timeout" | "error" | "incorrect";

export interface AgentEvalFailure {
  task_id: string;
  task_name: string | null;
  /** Sample prompt / question text for inspecting what was asked. */
  prompt?: string | null;
  /** Expected answer (option letter, number, math expression, code test). */
  expected?: string | null;
  status: string;
  kind: AgentEvalFailureKind;
  kind_label: string;
  timed_out: boolean;
  timeout_seconds: number | null;
  error: string | null;
  reason: string;
  reply: string | null;
  verification_missing: boolean;
  latency_ms: number;
  ended_at: string | null;
}

export interface AgentEvalFailureReport {
  failures: AgentEvalFailure[];
  summary: {
    total: number;
    timeouts: number;
    errors: number;
    incorrect: number;
    unverified: number;
    avg_latency_ms: number;
  };
}

export interface AgentEvalToolCall {
  turn_index: number;
  call_id: string | null;
  name: string;
  ok: boolean | null;
}

export interface AgentEvalTurnResult {
  index: number;
  instruction: string;
  reply: string | null;
  status: "completed" | "failed" | "stopped";
  latency_ms: number;
  usage: Record<string, unknown>;
  tool_calls: AgentEvalToolCall[];
  error: string | null;
  timed_out?: boolean;
}

export interface AgentEvalStateCheck {
  kind: "file" | "database" | "page";
  target: string;
  passed: boolean;
  detail: string;
}

export interface AgentEvalReport {
  schema_version: 1;
  manifest: {
    run_id: string;
    task_id: string;
    task_name: string;
    adapter: string;
    base_url: string;
    agent_id: string | null;
    target_kind: AgentEvalTargetKind;
    target_id: string;
    target_label: string | null;
    benchmark_id: string | null;
    model_name: string | null;
    turn_count: number;
    workspace_enabled: boolean;
    timeout_seconds: number | null;
    scoring_mode?: "auto" | "record";
    started_at: string;
    ended_at: string | null;
  };
  result: {
    task_id: string;
    session_id: string | null;
    reply: string | null;
    status: "completed" | "failed" | "stopped";
    latency_ms: number;
    usage: Record<string, unknown>;
    tool_calls: AgentEvalToolCall[];
    turns: AgentEvalTurnResult[];
    error: string | null;
    timed_out?: boolean;
  };
  score: {
    passed: boolean;
    missing: string[];
    forbidden: string[];
  };
  tool_score: {
    passed: boolean;
    missing: string[];
    forbidden: string[];
    call_count: number;
    failure_count: number;
    max_calls_exceeded: boolean;
    max_failures_exceeded: boolean;
    verification_required?: boolean;
    verification_missing?: boolean;
  };
  final_state_score: {
    passed: boolean;
    checks: AgentEvalStateCheck[];
  };
}

export interface AgentEvalRunSummary {
  id: string;
  task_id: string;
  task_name: string;
  target: AgentEvalTarget | null;
  benchmark_id: string | null;
  status: AgentEvalRunStatus;
  created_at: string;
  started_at: string | null;
  ended_at: string | null;
  error: string | null;
  report_path: string | null;
  result: AgentEvalReport | null;
}

async function fetchJson<T>(url: string, init?: RequestInit): Promise<T> {
  const response = await fetch(url, init);
  if (!response.ok) {
    const detail = await response
      .json()
      .then((value) => (typeof value?.detail === "string" ? value.detail : null))
      .catch(() => null);
    throw new Error(detail ?? `API ${response.status} ${response.statusText}`);
  }
  return response.json() as Promise<T>;
}

export async function getAgentEvalCapabilities(): Promise<AgentEvalCapabilities> {
  return fetchJson(`${AGENTEVAL_URL}/capabilities`, { cache: "no-store" });
}

export interface AgentEvalSettings {
  agent_concurrency: number;
  llm_concurrency: number;
  target_timeouts: Record<string, number>;
}

export async function updateAgentEvalSettings(payload: {
  agent_concurrency?: number;
  llm_concurrency?: number;
  target_timeouts?: Record<string, number | null>;
}): Promise<AgentEvalSettings> {
  return fetchJson(`${AGENTEVAL_URL}/settings`, {
    method: "PUT",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
}

export async function listAgentEvalTasks(): Promise<AgentEvalTaskRecord[]> {
  return fetchJson<{ tasks: AgentEvalTaskRecord[] }>(
    `${AGENTEVAL_URL}/evaluation-tasks`,
    { cache: "no-store" }
  ).then((data) => data.tasks);
}

export async function createAgentEvalTask(
  task: AgentEvalTask
): Promise<AgentEvalTaskRecord> {
  return fetchJson(`${AGENTEVAL_URL}/evaluation-tasks`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(task),
  });
}

export async function deleteAgentEvalTask(id: string): Promise<void> {
  const response = await fetch(
    `${AGENTEVAL_URL}/evaluation-tasks/${encodeURIComponent(id)}`,
    { method: "DELETE" }
  );
  if (!response.ok) throw new Error(`API ${response.status} ${response.statusText}`);
}

export async function listAgentEvalRuns(): Promise<AgentEvalRunSummary[]> {
  return fetchJson<{ runs: AgentEvalRunSummary[] }>(
    `${AGENTEVAL_URL}/evaluation-runs`,
    { cache: "no-store" }
  ).then((data) => data.runs);
}

/** All queued/running runs (untruncated), used for accurate live progress. */
export async function listActiveAgentEvalRuns(): Promise<AgentEvalRunSummary[]> {
  return fetchJson<{ runs: AgentEvalRunSummary[] }>(
    `${AGENTEVAL_URL}/evaluation-runs?active=1`,
    { cache: "no-store" }
  ).then((data) => data.runs);
}

export async function createAgentEvalRun(
  taskId: string,
  target?: AgentEvalTarget
): Promise<AgentEvalRunSummary> {
  return fetchJson(`${AGENTEVAL_URL}/evaluation-runs`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ task_id: taskId, target }),
  });
}

export async function getAgentEvalRun(
  runId: string
): Promise<AgentEvalRunSummary> {
  return fetchJson(`${AGENTEVAL_URL}/evaluation-runs/${encodeURIComponent(runId)}`, {
    cache: "no-store",
  });
}

export async function listAgentEvalBenchmarks(): Promise<AgentEvalBenchmark[]> {
  return fetchJson<{ benchmarks: AgentEvalBenchmark[] }>(
    `${AGENTEVAL_URL}/benchmarks`,
    { cache: "no-store" }
  ).then((data) => data.benchmarks);
}

export async function listAgentEvalTargets(): Promise<AgentEvalTargetPreset[]> {
  return fetchJson<{ targets: AgentEvalTargetPreset[] }>(
    `${AGENTEVAL_URL}/targets`,
    { cache: "no-store" }
  ).then((data) => data.targets);
}

export async function installAgentEvalBenchmarkTasks(
  benchmarkId: string,
  tasks: AgentEvalTask[]
): Promise<{ benchmark_id: string; task_count: number }> {
  return fetchJson(
    `${AGENTEVAL_URL}/benchmarks/${encodeURIComponent(benchmarkId)}/tasks`,
    {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ tasks }),
    }
  );
}

export async function getAgentEvalLeaderboard(
  benchmarkId: string
): Promise<AgentEvalLeaderboardEntry[]> {
  return fetchJson<{ leaderboard: AgentEvalLeaderboardEntry[] }>(
    `${AGENTEVAL_URL}/benchmarks/${encodeURIComponent(benchmarkId)}/leaderboard`,
    { cache: "no-store" }
  ).then((data) => data.leaderboard);
}

export async function createAgentEvalBenchmarkRuns(
  benchmarkId: string,
  targets: AgentEvalTarget[],
  limit: number,
  options?: { samplesPerTask?: number; passK?: number | null }
): Promise<{
  benchmark_id: string;
  task_count: number;
  target_count: number;
  samples_per_task?: number;
  pass_k?: number;
  runs: AgentEvalRunSummary[];
}> {
  const body: Record<string, unknown> = { targets, limit };
  if (options?.samplesPerTask && options.samplesPerTask > 1) {
    body.samples_per_task = options.samplesPerTask;
  }
  if (options?.passK) {
    body.pass_k = options.passK;
  }
  return fetchJson(
    `${AGENTEVAL_URL}/benchmarks/${encodeURIComponent(benchmarkId)}/runs`,
    {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    }
  );
}

export async function importGaiaTextTasks(
  split: "all" | "validation" | "test" = "all"
): Promise<{ task_count: number; splits: Record<string, number> }> {
  return fetchJson(
    `${AGENTEVAL_URL}/benchmarks/gaia/import-text?split=${encodeURIComponent(split)}`,
    { method: "POST" }
  );
}

/** Download the full public dataset of the selected benchmark only. */
export async function importBenchmarkDataset(
  benchmarkId: string,
  options?: { force?: boolean }
): Promise<{
  task_count: number;
  splits: Record<string, number>;
  mode: "scored" | "record";
  dataset: string;
  note: string;
  skipped?: boolean;
  message?: string;
}> {
  const query = options?.force ? "?force=1" : "";
  return fetchJson(
    `${AGENTEVAL_URL}/benchmarks/${encodeURIComponent(benchmarkId)}/import-dataset${query}`,
    { method: "POST" }
  );
}

/**
 * Import a manually supplied dataset file for one benchmark (official rows
 * JSON/JSONL or normalized EvalTask JSONL). Used when the automatic download
 * is rate-limited or blocked.
 */
export async function importBenchmarkFile(
  benchmarkId: string,
  file: File | Blob
): Promise<{ benchmark_id: string; task_count: number; mode: string; note: string }> {
  const response = await fetch(
    `${AGENTEVAL_URL}/benchmarks/${encodeURIComponent(benchmarkId)}/import-file`,
    {
      method: "POST",
      body: file,
      headers: { "Content-Type": "application/octet-stream" },
    }
  );
  if (!response.ok) {
    const detail = await response
      .json()
      .then((value) => (typeof value?.detail === "string" ? value.detail : null))
      .catch(() => null);
    throw new Error(detail ?? `API ${response.status} ${response.statusText}`);
  }
  return response.json() as Promise<{
    benchmark_id: string;
    task_count: number;
    mode: string;
    note: string;
  }>;
}

export async function getAgentEvalFailures(
  benchmarkId: string,
  target: AgentEvalTarget
): Promise<AgentEvalFailureReport> {
  const params = new URLSearchParams({
    target_kind: target.kind,
    target_id: target.target_id,
  });
  if (target.agent_id) params.set("agent_id", target.agent_id);
  return fetchJson<AgentEvalFailureReport>(
    `${AGENTEVAL_URL}/benchmarks/${encodeURIComponent(benchmarkId)}/failures?${params.toString()}`,
    { cache: "no-store" }
  );
}

export async function deleteAgentEvalLeaderboardEntry(
  benchmarkId: string,
  target: AgentEvalTarget
): Promise<number> {
  const params = new URLSearchParams({
    target_kind: target.kind,
    target_id: target.target_id,
  });
  if (target.agent_id) params.set("agent_id", target.agent_id);
  const response = await fetch(
    `${AGENTEVAL_URL}/benchmarks/${encodeURIComponent(benchmarkId)}/results?${params.toString()}`,
    { method: "DELETE" }
  );
  if (!response.ok) {
    throw new Error(`delete evaluation result failed: ${response.status}`);
  }
  const data = (await response.json()) as { deleted: number };
  return data.deleted;
}

export interface AgentEvalOfficialScoreTask {
  task_id: string;
  score?: number | boolean | null;
  bugs_total?: number | null;
  bugs_resolved?: number | null;
}

export interface AgentEvalOfficialScoreRequest {
  target_id: string;
  label?: string | null;
  agent?: string | null;
  harness?: string | null;
  source?: string | null;
  tasks?: AgentEvalOfficialScoreTask[];
  score?: number | null;
  samples?: number | null;
}

export interface AgentEvalOfficialScoreRecord {
  id: string;
  benchmark_id: string;
  target_id: string;
  target_label: string | null;
  agent: string | null;
  harness: string | null;
  source: string | null;
  score: number;
  metric: string | null;
  method: string;
  samples: number;
  details: Record<string, unknown>;
  created_at: string;
  updated_at: string;
}

/** Import one official harness score (per-task results or an aggregate). */
export async function importAgentEvalOfficialScores(
  benchmarkId: string,
  payload: AgentEvalOfficialScoreRequest
): Promise<AgentEvalOfficialScoreRecord> {
  return fetchJson(
    `${AGENTEVAL_URL}/benchmarks/${encodeURIComponent(benchmarkId)}/official-scores`,
    {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    }
  );
}

export async function deleteAgentEvalOfficialScore(
  benchmarkId: string,
  targetId: string
): Promise<number> {
  const response = await fetch(
    `${AGENTEVAL_URL}/benchmarks/${encodeURIComponent(benchmarkId)}/official-scores/${encodeURIComponent(targetId)}`,
    { method: "DELETE" }
  );
  if (!response.ok) {
    throw new Error(`delete official score failed: ${response.status}`);
  }
  const data = (await response.json()) as { deleted: number };
  return data.deleted;
}

export interface AgentEvalMatrixTarget {
  key: string;
  label: string;
  detail: string;
  kind: "opentalos" | "external" | "llm" | "official";
  target_id: string;
  agent_id?: string | null;
}

export interface AgentEvalMatrixCell {
  score: number;
  samples: number | null;
  source: "runs" | "official";
  passed: number | null;
  failed: number | null;
  avg_latency_ms?: number | null;
  total_tokens?: number | null;
  timeouts?: number | null;
  errors?: number | null;
  incorrect?: number | null;
  recorded?: number | null;
}

export interface AgentEvalMatrixRow {
  id: string;
  name: string;
  category: string;
  metric: string;
  metric_unit: string;
  score_rule: string;
  score_method?: string | null;
  target_kinds: AgentEvalTargetKind[];
  installed: boolean;
  task_count: number;
  cells: Record<string, AgentEvalMatrixCell>;
}

export interface AgentEvalScoreMatrix {
  scope: "llm" | "agent" | null;
  targets: AgentEvalMatrixTarget[];
  benchmarks: AgentEvalMatrixRow[];
}

/** Industry-style score matrix: rows = benchmarks, columns = targets. */
export async function getAgentEvalScoreMatrix(
  scope: "llm" | "agent"
): Promise<AgentEvalScoreMatrix> {
  return fetchJson(
    `${AGENTEVAL_URL}/benchmarks/matrix?scope=${encodeURIComponent(scope)}`,
    { cache: "no-store" }
  );
}

export interface AgentEvalRemoteImportRequest {
  source: "huggingface" | "modelscope";
  dataset: string;
  name?: string | null;
  benchmark_id?: string | null;
  config?: string | null;
  split?: string | null;
  question_field?: string | null;
  answer_field?: string | null;
  choices_field?: string | null;
  limit?: number | null;
}

export interface AgentEvalRemoteImportResponse {
  benchmark_id: string;
  name: string;
  task_count: number;
  source: string;
  dataset: string;
  resolved: Record<string, unknown>;
  source_url: string;
}

/** Download a public dataset from HuggingFace / ModelScope as a custom benchmark. */
export async function importRemoteBenchmark(
  payload: AgentEvalRemoteImportRequest
): Promise<AgentEvalRemoteImportResponse> {
  return fetchJson(`${AGENTEVAL_URL}/benchmarks/import-remote`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
}

export async function getAgentEvalReport(
  runId: string
): Promise<AgentEvalReport> {
  return fetchJson(
    `${AGENTEVAL_URL}/evaluation-runs/${encodeURIComponent(runId)}/report`,
    { cache: "no-store" }
  );
}
