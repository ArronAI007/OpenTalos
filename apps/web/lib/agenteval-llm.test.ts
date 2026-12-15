import { describe, expect, test } from "vitest";

import {
  agentBenchmarks,
  buildLlmTarget,
  EMPTY_LLM_DRAFT,
  llmBenchmarks,
  llmTargetKey,
  llmTargets,
  llmTargetSummary,
  normalizeRemoteDatasetId,
  parseLlmTaskLimit,
  resolveLlmBenchmarkSelection,
} from "@/lib/agenteval-llm";
import type {
  AgentEvalBenchmark,
  AgentEvalTargetPreset,
} from "@/lib/agenteval-api";

function benchmark(
  id: string,
  targetKinds: AgentEvalBenchmark["target_kinds"]
): AgentEvalBenchmark {
  return {
    id,
    name: id.toUpperCase(),
    category: "knowledge",
    description: "",
    source_url: "https://example.test",
    official_variants: ["test"],
    environment: "",
    scoring: "",
    install_hint: "",
    metric: "Acc",
    remote_dataset: "owner/dataset",
    dataset_mode: "scored",
    dataset_label: "dataset",
    dataset_license: "MIT",
    dataset_note: "",
    target_kinds: targetKinds,
    installed: false,
    task_count: 0,
    tasks_path: "",
    adapter_env: "",
  };
}

describe("llm benchmark / target filters", () => {
  test("splits the catalog by target kind", () => {
    const benchmarks = [
      benchmark("gaia", ["opentalos", "external"]),
      benchmark("mmlu", ["llm"]),
      benchmark("gsm8k", ["llm"]),
    ];
    expect(llmBenchmarks(benchmarks).map((item) => item.id)).toEqual([
      "mmlu",
      "gsm8k",
    ]);
    expect(agentBenchmarks(benchmarks).map((item) => item.id)).toEqual(["gaia"]);
  });

  test("keeps only llm targets and keys them by id + model", () => {
    const targets: AgentEvalTargetPreset[] = [
      { kind: "opentalos", target_id: "opentalos", available: true },
      {
        kind: "llm",
        target_id: "app-model",
        model: "kimi-k3",
        available: true,
      },
      {
        kind: "llm",
        target_id: "app-model",
        model: "deepseek-v4",
        available: true,
      },
    ];
    const llm = llmTargets(targets);
    expect(llm).toHaveLength(2);
    expect(new Set(llm.map(llmTargetKey)).size).toBe(2);
    expect(llmTargetKey(llm[0])).toBe("llm:app-model:kimi-k3");
  });
});

describe("buildLlmTarget", () => {
  test("builds an ad-hoc target from the form", () => {
    const target = buildLlmTarget({
      ...EMPTY_LLM_DRAFT,
      model: " deepseek-chat ",
      provider: "openai-compatible",
      baseUrl: "https://api.deepseek.com/v1",
      apiKeyEnv: "DEEPSEEK_API_KEY",
      maxTokens: "2048",
      temperature: "0",
    });
    expect(target).toMatchObject({
      kind: "llm",
      target_id: "deepseek-chat",
      label: "deepseek-chat",
      model: "deepseek-chat",
      provider: "openai-compatible",
      base_url: "https://api.deepseek.com/v1",
      api_key_env: "DEEPSEEK_API_KEY",
      max_tokens: 2048,
      temperature: 0,
      available: true,
    });
  });

  test("keeps an explicit target id and optional fields empty", () => {
    const target = buildLlmTarget({
      ...EMPTY_LLM_DRAFT,
      model: "claude-x",
      targetId: "claude-prod",
      provider: "anthropic",
    });
    expect(target.target_id).toBe("claude-prod");
    expect(target.base_url).toBeNull();
    expect(target.api_key_env).toBeNull();
    expect(target.max_tokens).toBeNull();
    expect(target.temperature).toBeNull();
  });

  test.each([
    [{ ...EMPTY_LLM_DRAFT, model: "   " }, "模型名不能为空"],
    [{ ...EMPTY_LLM_DRAFT, model: "m", maxTokens: "abc" }, "必须是数字"],
    [{ ...EMPTY_LLM_DRAFT, model: "m", maxTokens: "0" }, "正整数"],
    [{ ...EMPTY_LLM_DRAFT, model: "m", temperature: "3" }, "0 到 2"],
    [{ ...EMPTY_LLM_DRAFT, model: "m", baseUrl: "ftp://x" }, "http(s) URL"],
  ])("rejects invalid drafts", (draft, message) => {
    expect(() => buildLlmTarget(draft)).toThrow(message);
  });
});

describe("llmTargetSummary", () => {
  test("names the model and wire protocol", () => {
    expect(
      llmTargetSummary({
        kind: "llm",
        target_id: "app-model",
        model: "kimi-k3",
        provider: "openai-compatible",
      })
    ).toBe("kimi-k3 · OpenAI 兼容");
    expect(
      llmTargetSummary({
        kind: "llm",
        target_id: "c",
        model: "claude-x",
        provider: "anthropic",
      })
    ).toBe("claude-x · Anthropic");
  });
});

describe("parseLlmTaskLimit", () => {
  test("supports fixed counts and the full set", () => {
    expect(parseLlmTaskLimit("10", 200)).toBe(10);
    expect(parseLlmTaskLimit("all", 14042)).toBe(14042);
    expect(parseLlmTaskLimit("all", 0)).toBe(1);
    expect(parseLlmTaskLimit("abc", 50)).toBe(20);
    expect(parseLlmTaskLimit("500", 20)).toBe(20);
  });
});

describe("normalizeRemoteDatasetId", () => {
  test.each([
    ["huggingface", "openai/gsm8k", "openai/gsm8k"],
    [
      "huggingface",
      "https://huggingface.co/datasets/openai/gsm8k/tree/main",
      "openai/gsm8k",
    ],
    [
      "modelscope",
      "https://modelscope.cn/datasets/AI-ModelScope/gsm8k",
      "AI-ModelScope/gsm8k",
    ],
    [
      "modelscope",
      "https://www.modelscope.cn/datasets/AI-ModelScope/gsm8k/tree/master",
      "AI-ModelScope/gsm8k",
    ],
  ])("extracts owner/name for %s", (source, value, expected) => {
    expect(
      normalizeRemoteDatasetId(
        source as "huggingface" | "modelscope",
        value
      )
    ).toBe(expected);
  });
});

describe("resolveLlmBenchmarkSelection", () => {
  const available = ["gsm8k", "mmlu", "humaneval"];

  test("selects all benchmarks on a first visit", () => {
    expect(Array.from(resolveLlmBenchmarkSelection(null, available))).toEqual(
      available
    );
  });

  test("keeps an explicit clear-all selection", () => {
    expect(Array.from(resolveLlmBenchmarkSelection("", available))).toEqual(
      []
    );
  });

  test("keeps valid saved ids and falls back when every id is stale", () => {
    expect(
      Array.from(
        resolveLlmBenchmarkSelection("stale,mmlu", available)
      )
    ).toEqual(["mmlu"]);
    expect(
      Array.from(
        resolveLlmBenchmarkSelection("removed-a,removed-b", available)
      )
    ).toEqual(available);
  });
});
