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

export interface AgentEvalCapabilities {
  schema_version: number;
  adapter: string;
  base_url: string;
  inspect_available: boolean;
  max_concurrency: number;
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
    model_name: string | null;
    turn_count: number;
    workspace_enabled: boolean;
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

export async function createAgentEvalRun(
  taskId: string
): Promise<AgentEvalRunSummary> {
  return fetchJson(`${AGENTEVAL_URL}/evaluation-runs`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ task_id: taskId }),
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
