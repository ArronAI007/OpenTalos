import type {
  AgentEvalBenchmark,
  AgentEvalLlmProvider,
  AgentEvalTarget,
  AgentEvalTargetPreset,
} from "./agenteval-api";

/** Benchmarks that run a bare model instead of an agent. */
export function llmBenchmarks(
  benchmarks: readonly AgentEvalBenchmark[]
): AgentEvalBenchmark[] {
  return benchmarks.filter(
    (benchmark) =>
      benchmark.target_kinds.includes("llm") ||
      Boolean(benchmark.model_leaderboard)
  );
}

/** Agent benchmarks keep their existing target selection. */
export function agentBenchmarks(
  benchmarks: readonly AgentEvalBenchmark[]
): AgentEvalBenchmark[] {
  return benchmarks.filter(
    (benchmark) => !benchmark.target_kinds.includes("llm")
  );
}

export function llmTargets(
  targets: readonly AgentEvalTargetPreset[]
): AgentEvalTargetPreset[] {
  return targets.filter((target) => target.kind === "llm");
}

export function llmTargetKey(target: AgentEvalTarget): string {
  return `llm:${target.target_id}:${target.model ?? ""}`;
}

export interface LlmTargetDraft {
  model: string;
  targetId: string;
  provider: AgentEvalLlmProvider;
  baseUrl: string;
  apiKeyEnv: string;
  maxTokens: string;
  temperature: string;
}

export const EMPTY_LLM_DRAFT: LlmTargetDraft = {
  model: "",
  targetId: "",
  provider: "openai-compatible",
  baseUrl: "",
  apiKeyEnv: "",
  maxTokens: "",
  temperature: "",
};

export const DEFAULT_LLM_BASE_URLS: Record<AgentEvalLlmProvider, string> = {
  "openai-compatible": "https://api.openai.com/v1",
  anthropic: "https://api.anthropic.com",
};

function optionalNumber(
  value: string,
  label: string
): number | null {
  const trimmed = value.trim();
  if (!trimmed) return null;
  const parsed = Number(trimmed);
  if (!Number.isFinite(parsed)) {
    throw new Error(`${label}必须是数字`);
  }
  return parsed;
}

/** Validate the ad-hoc model form and build a selectable LLM target. */
export function buildLlmTarget(
  draft: LlmTargetDraft
): AgentEvalTargetPreset {
  const model = draft.model.trim();
  if (!model) throw new Error("模型名不能为空");
  const targetId = draft.targetId.trim() || model;
  const maxTokens = optionalNumber(draft.maxTokens, "最大输出 Token ");
  if (maxTokens !== null && (!Number.isInteger(maxTokens) || maxTokens < 1)) {
    throw new Error("最大输出 Token 必须是正整数");
  }
  const temperature = optionalNumber(draft.temperature, "温度");
  if (temperature !== null && (temperature < 0 || temperature > 2)) {
    throw new Error("温度必须在 0 到 2 之间");
  }
  const baseUrl = draft.baseUrl.trim();
  if (baseUrl && !/^https?:\/\//i.test(baseUrl)) {
    throw new Error("API 地址必须是 http(s) URL");
  }
  return {
    kind: "llm",
    target_id: targetId,
    label: model,
    provider: draft.provider,
    model,
    base_url: baseUrl || null,
    api_key_env: draft.apiKeyEnv.trim() || null,
    max_tokens: maxTokens,
    temperature,
    available: true,
  };
}

/** Short model description used in target rows and leaderboard cells. */
export function llmTargetSummary(target: AgentEvalTarget): string {
  const model = target.model || target.target_id;
  const provider =
    target.provider === "anthropic" ? "Anthropic" : "OpenAI 兼容";
  return `${model} · ${provider}`;
}

/** Parse the "前 N 条 / 全部" selector into the API's `limit` field. */
export function parseLlmTaskLimit(value: string, total: number): number {
  if (value === "all") return Math.max(1, total);
  const parsed = Number.parseInt(value, 10);
  if (!Number.isFinite(parsed) || parsed < 1) return 20;
  return Math.min(parsed, Math.max(1, total));
}

/** Accept either an owner/name pair or a dataset page URL from HF / ModelScope. */
export function normalizeRemoteDatasetId(
  source: "huggingface" | "modelscope",
  value: string
): string {
  const trimmed = value.trim();
  if (!trimmed) return "";
  try {
    const url = new URL(trimmed);
    const host = url.hostname.toLowerCase().replace(/^www\./, "");
    const allowed =
      source === "huggingface"
        ? host === "huggingface.co"
        : host === "modelscope.cn";
    if (allowed) {
      const parts = url.pathname
        .split("/")
        .map((part) => part.trim())
        .filter(Boolean);
      if (parts[0] === "datasets" && parts.length >= 3) {
        return `${parts[1]}/${parts[2]}`;
      }
    }
  } catch {
    // Plain owner/name input is handled below.
  }
  return trimmed
    .replace(/^datasets\//, "")
    .replace(/^\/+|\/+$/g, "");
}

/**
 * Restore the multi-select state without confusing a first visit with an
 * explicit "clear all". Stale saved ids fall back to selecting everything.
 */
export function resolveLlmBenchmarkSelection(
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
