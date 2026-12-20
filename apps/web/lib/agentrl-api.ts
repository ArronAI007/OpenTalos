export const AGENTRL_URL = process.env.NEXT_PUBLIC_AGENTRL_URL || "http://localhost:8420";
// start.sh 在 agentrl 依赖装不上（如 macOS x86_64 无 torch wheel）时置 1
export const AGENTRL_UNSUPPORTED = process.env.NEXT_PUBLIC_AGENTRL_UNSUPPORTED === "1";

export interface AgentRLConfig {
  sft_samples: number;
  sft_steps: number;
  grpo_samples: number;
  grpo_steps: number;
}

export interface AgentRLComparison {
  question: string;
  before: string;
  after: string;
  expected: string;
}

export type AgentRLHarness = "agent_lightning" | "rllm" | "opentalos" | "external";
export type AgentRLBackend = "verl" | "areal";

export interface AgentRLCapability {
  id: AgentRLHarness | AgentRLBackend;
  name: string;
  available: boolean;
  reason: string | null;
  capabilities: string[];
}

export interface AgentRLCapabilities {
  harnesses: AgentRLCapability[];
  capture_sources?: AgentRLCapability[];
  backends: AgentRLCapability[];
  supported_pairs: Array<{ harness: AgentRLHarness; backend: AgentRLBackend }>;
  evaluation_worker: {
    available: boolean;
    reason: string | null;
    capabilities: string[];
  };
  model_registry: {
    backend: string;
    available: boolean;
    reason: string | null;
    capabilities: string[];
  };
}

export interface AgentRLCaptureRun {
  id: string;
  created_at: string;
  updated_at: string;
  harness: AgentRLHarness;
  name: string;
  status: "capturing" | "completed" | "failed";
  config: Record<string, unknown>;
  manifest: Record<string, unknown>;
  episode_count: number;
  error: string | null;
}

export interface AgentRLCaptureTrace {
  id: string;
  title: string;
  subtitle: string;
  preview?: string | null;
  updated_at?: string | null;
  source: string;
}

export interface AgentRLEpisodeStep {
  index: number;
  prompt_token_ids: number[];
  completion_token_ids: number[];
  logprobs: number[];
  tool_name: string | null;
  tool_arguments?: string | null;
  observation: string | null;
  metadata?: Record<string, unknown>;
}

export interface AgentRLEpisode {
  schema_version: number;
  id: string;
  capture_run_id?: string;
  task_id: string;
  agent_id: string | null;
  model_id: string | null;
  status: "completed" | "failed" | "cancelled";
  final_reward: number;
  steps: AgentRLEpisodeStep[];
  metadata?: Record<string, unknown>;
  created_at: string;
}

export interface AgentRLDataset {
  id: string;
  created_at: string;
  name: string;
  harness: AgentRLHarness | "mixed";
  status: "ready";
  episode_count: number;
  digest: string;
  path: string;
  manifest: Record<string, unknown>;
}

export interface AgentRLTrainingJob {
  id: string;
  created_at: string;
  updated_at: string;
  dataset_id: string;
  harness: AgentRLHarness;
  backend: AgentRLBackend;
  algorithm: string;
  status: "queued" | "running" | "completed" | "failed" | "cancelled";
  external_id: string | null;
  manifest: Record<string, unknown>;
  metrics: Record<string, unknown>;
  artifacts: Array<Record<string, unknown>>;
  error: string | null;
}

export type AgentRLEvaluationStatus =
  | "queued"
  | "running"
  | "completed"
  | "failed"
  | "cancelled";

export type AgentRLReleaseStatus =
  | "candidate"
  | "approved"
  | "released"
  | "rejected";

export interface AgentRLGateResult {
  passed?: boolean;
  reasons?: string[];
  baseline_reward?: number | null;
  candidate_reward?: number | null;
  delta?: number | null;
  pass_rate?: number | null;
  regressions?: number;
  case_count?: number;
}

export interface AgentRLEvaluation {
  id: string;
  created_at: string;
  updated_at: string;
  training_job_id: string;
  dataset_id: string;
  harness: AgentRLHarness;
  name: string;
  status: AgentRLEvaluationStatus;
  external_id: string | null;
  baseline_model: string;
  candidate_model: string | null;
  manifest: Record<string, unknown>;
  metrics: Record<string, unknown>;
  cases: Array<Record<string, unknown>>;
  artifacts: Array<Record<string, unknown>>;
  gates: AgentRLGateResult;
  release_status: AgentRLReleaseStatus;
  release_label: string | null;
  error: string | null;
}

export interface AgentRLModelRelease {
  id: string;
  created_at: string;
  evaluation_id: string;
  label: string;
  registry: string;
  revision: string;
  digest: string;
  artifact_name: string;
  channel: string;
  active: boolean;
  manifest: Record<string, unknown>;
}

export interface AgentRLRun {
  id: string;
  created_at: string;
  status: "running" | "completed" | "failed";
  config: AgentRLConfig;
  metrics: { sft_loss: number[]; grpo_reward: number[] };
  result: AgentRLComparison[] | null;
  error: string | null;
}

async function fetchJson<T>(url: string, init?: RequestInit): Promise<T> {
  const res = await fetch(url, init);
  if (!res.ok) throw new Error(`API ${res.status} ${res.statusText}`);
  return res.json();
}

export async function createAgentRLRun(config: AgentRLConfig): Promise<AgentRLRun> {
  return fetchJson<AgentRLRun>(`${AGENTRL_URL}/runs`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(config),
  });
}

export async function listAgentRLRuns(): Promise<AgentRLRun[]> {
  return fetchJson<{ runs: AgentRLRun[] }>(`${AGENTRL_URL}/runs`, { cache: "no-store" }).then((d) => d.runs);
}

export async function getAgentRLRun(id: string): Promise<AgentRLRun> {
  return fetchJson<AgentRLRun>(`${AGENTRL_URL}/runs/${id}`, { cache: "no-store" });
}

export async function deleteAgentRLRun(id: string): Promise<void> {
  const res = await fetch(`${AGENTRL_URL}/runs/${id}`, { method: "DELETE" });
  if (!res.ok) throw new Error(`API ${res.status} ${res.statusText}`);
}

export async function getAgentRLCapabilities(): Promise<AgentRLCapabilities> {
  return fetchJson<AgentRLCapabilities>(`${AGENTRL_URL}/capabilities`, {
    cache: "no-store",
  });
}

export async function listAgentRLCaptureRuns(): Promise<AgentRLCaptureRun[]> {
  return fetchJson<{ runs: AgentRLCaptureRun[] }>(
    `${AGENTRL_URL}/capture-runs`,
    { cache: "no-store" }
  ).then((data) => data.runs);
}

export async function listAgentRLCaptureTraces(
  source: string,
  agent?: string
): Promise<AgentRLCaptureTrace[]> {
  const query = agent ? `?agent=${encodeURIComponent(agent)}` : "";
  return fetchJson<{ source: string; traces: AgentRLCaptureTrace[] }>(
    `${AGENTRL_URL}/capture-sources/${encodeURIComponent(source)}/traces${query}`,
    { cache: "no-store" }
  ).then((data) => data.traces);
}

export async function createAgentRLCaptureRun(input: {
  harness: AgentRLHarness;
  name: string;
  agent_id?: string;
  upstream_base_url?: string;
  trace_ids?: string[] | null;
}): Promise<AgentRLCaptureRun> {
  return fetchJson<AgentRLCaptureRun>(`${AGENTRL_URL}/capture-runs`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(input),
  });
}

export async function deleteAgentRLCaptureRun(id: string): Promise<void> {
  await fetchJson(`${AGENTRL_URL}/capture-runs/${encodeURIComponent(id)}`, {
    method: "DELETE",
  });
}

export async function completeAgentRLCaptureRun(
  id: string
): Promise<AgentRLCaptureRun> {
  return fetchJson<AgentRLCaptureRun>(
    `${AGENTRL_URL}/capture-runs/${encodeURIComponent(id)}/complete`,
    { method: "POST" }
  );
}

export async function listAgentRLEpisodes(
  captureRunId?: string
): Promise<AgentRLEpisode[]> {
  const query = captureRunId
    ? `?capture_run_id=${encodeURIComponent(captureRunId)}`
    : "";
  return fetchJson<{ episodes: AgentRLEpisode[] }>(
    `${AGENTRL_URL}/episodes${query}`,
    { cache: "no-store" }
  ).then((data) => data.episodes);
}

export async function listAgentRLDatasets(): Promise<AgentRLDataset[]> {
  return fetchJson<{ datasets: AgentRLDataset[] }>(
    `${AGENTRL_URL}/datasets`,
    { cache: "no-store" }
  ).then((data) => data.datasets);
}

export async function buildAgentRLDataset(input: {
  name: string;
  capture_run_id: string;
}): Promise<AgentRLDataset> {
  return fetchJson<AgentRLDataset>(`${AGENTRL_URL}/datasets`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(input),
  });
}

export async function listAgentRLTrainingJobs(): Promise<AgentRLTrainingJob[]> {
  return fetchJson<{ jobs: AgentRLTrainingJob[] }>(
    `${AGENTRL_URL}/training-jobs`,
    { cache: "no-store" }
  ).then((data) => data.jobs);
}

export async function createAgentRLTrainingJob(input: {
  dataset_id: string;
  harness: AgentRLHarness;
  backend: AgentRLBackend;
  algorithm: string;
  model: string;
  auto_regression?: {
    baseline_model: string;
    candidate_model?: string;
    gate: {
      minimum_delta: number;
      minimum_pass_rate: number;
      maximum_regressions: number;
      minimum_cases: number;
      allow_simulated: boolean;
    };
    hyperparameters?: Record<string, unknown>;
  };
}): Promise<AgentRLTrainingJob> {
  return fetchJson<AgentRLTrainingJob>(`${AGENTRL_URL}/training-jobs`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(input),
  });
}

export async function cancelAgentRLTrainingJob(
  id: string
): Promise<AgentRLTrainingJob> {
  return fetchJson<AgentRLTrainingJob>(
    `${AGENTRL_URL}/training-jobs/${encodeURIComponent(id)}/cancel`,
    { method: "POST" }
  );
}

export async function listAgentRLEvaluations(): Promise<AgentRLEvaluation[]> {
  return fetchJson<{ evaluations: AgentRLEvaluation[] }>(
    `${AGENTRL_URL}/evaluations`,
    { cache: "no-store" }
  ).then((data) => data.evaluations);
}

export async function createAgentRLEvaluation(input: {
  name: string;
  training_job_id: string;
  baseline_model: string;
  candidate_model?: string;
  gate?: {
    minimum_delta: number;
    minimum_pass_rate: number;
    maximum_regressions: number;
    minimum_cases: number;
    allow_simulated: boolean;
  };
}): Promise<AgentRLEvaluation> {
  return fetchJson<AgentRLEvaluation>(`${AGENTRL_URL}/evaluations`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(input),
  });
}

export async function cancelAgentRLEvaluation(
  id: string
): Promise<AgentRLEvaluation> {
  return fetchJson<AgentRLEvaluation>(
    `${AGENTRL_URL}/evaluations/${encodeURIComponent(id)}/cancel`,
    { method: "POST" }
  );
}

export async function releaseAgentRLEvaluation(input: {
  id: string;
  status: AgentRLReleaseStatus;
  label?: string;
  channel?: string;
}): Promise<AgentRLEvaluation & { model_release?: AgentRLModelRelease }> {
  return fetchJson<AgentRLEvaluation & { model_release?: AgentRLModelRelease }>(
    `${AGENTRL_URL}/evaluations/${encodeURIComponent(input.id)}/release`,
    {
      method: "PATCH",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        status: input.status,
        label: input.label,
        channel: input.channel || "production",
      }),
    }
  );
}

export async function listAgentRLModelReleases(): Promise<AgentRLModelRelease[]> {
  return fetchJson<{ releases: AgentRLModelRelease[] }>(
    `${AGENTRL_URL}/model-releases`,
    { cache: "no-store" }
  ).then((data) => data.releases);
}

export async function activateAgentRLModelRelease(input: {
  label: string;
  channel: string;
}): Promise<AgentRLModelRelease> {
  const query = `?channel=${encodeURIComponent(input.channel)}`;
  return fetchJson<AgentRLModelRelease>(
    `${AGENTRL_URL}/model-releases/${encodeURIComponent(input.label)}/activate${query}`,
    { method: "POST" }
  );
}

export async function verifyAgentRLModelRelease(label: string): Promise<{
  label: string;
  verified: boolean;
  digest: string;
  manifest: Record<string, unknown>;
}> {
  return fetchJson(
    `${AGENTRL_URL}/model-releases/${encodeURIComponent(label)}/verify`,
    { cache: "no-store" }
  );
}
