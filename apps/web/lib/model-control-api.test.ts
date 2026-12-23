import { afterEach, describe, expect, test, vi } from "vitest";
import {
  addControlPlaneModel,
  createRoutingGroup,
  getEmbeddingConfig,
  listUsageRequests,
  modelControlModelsUrl,
  saveEmbeddingConfig,
  updateControlPlaneModel,
  usageCsvUrl,
  modelControlPresetDefaults,
  parseRoutingTargets,
  parseWeightedRoutingTargets,
} from "./model-control-api";

describe("modelControlPresetDefaults", () => {
  test("keeps custom compatible providers blank", () => {
    expect(
      modelControlPresetDefaults({
        id: "openai-compatible",
        label: "OpenAI-compatible",
        backend: "openai-compatible",
        default_base_url: null,
        api_key_label: "API key",
        supports_model_discovery: true,
        category: "provider",
      })
    ).toEqual({ backend: "openai-compatible", baseUrl: "" });
  });

  test("applies a provider default base url", () => {
    expect(
      modelControlPresetDefaults({
        id: "deepseek",
        label: "DeepSeek",
        backend: "openai-compatible",
        default_base_url: "https://api.deepseek.com",
        api_key_label: "API key",
        supports_model_discovery: true,
        category: "provider",
      })
    ).toEqual({
      backend: "openai-compatible",
      baseUrl: "https://api.deepseek.com",
    });
  });
});

describe("modelControlModelsUrl", () => {
  test("encodes account and search filters", () => {
    expect(modelControlModelsUrl("http://localhost:8400", "account 1", "gpt 4")).toBe(
      "http://localhost:8400/api/model-control/models?account_id=account+1&q=gpt+4"
    );
  });
});

describe("parseRoutingTargets", () => {
  test("parses comma and newline separated routing targets", () => {
    expect(parseRoutingTargets("openai/gpt-4o, group/backup\nanthropic/claude")).toEqual([
      { target: "openai/gpt-4o", weight: 1 },
      { target: "group/backup", weight: 1 },
      { target: "anthropic/claude", weight: 1 },
    ]);
  });

  test("parses explicit routing weights", () => {
    expect(
      parseWeightedRoutingTargets("openai/gpt-5 | 3, group/backup @ 2")
    ).toEqual([
      { target: "openai/gpt-5", weight: 3 },
      { target: "group/backup", weight: 2 },
    ]);
  });
});


afterEach(() => {
  vi.unstubAllGlobals();
});

describe("embedding model control API", () => {
  test("add/update model, embedding config and routing purpose use expected payloads", async () => {
    const calls: Array<{ url: string; init?: RequestInit }> = [];
    vi.stubGlobal(
      "fetch",
      vi.fn(async (url: string, init?: RequestInit) => {
        calls.push({ url, init });
        return {
          ok: true,
          json: async () => ({ max_inputs: 64, max_chars_per_input: 32000, max_total_chars: 256000, purpose: "embedding" }),
        } as Response;
      })
    );
    await addControlPlaneModel("acc1", { model_id: "emb", purpose: "embedding" });
    await updateControlPlaneModel("m1", { purpose: "chat" });
    await getEmbeddingConfig();
    await saveEmbeddingConfig({ max_inputs: 64 });
    await createRoutingGroup({
      name: "embed", mode: "order", members: [{ target: "a/b", weight: 1 }], sticky: true, purpose: "embedding",
    });
    expect(calls[0].url).toContain("/api/model-control/accounts/acc1/models");
    expect(calls[0].init?.method).toBe("POST");
    expect(JSON.parse(String(calls[0].init?.body))).toEqual({ model_id: "emb", purpose: "embedding" });
    expect(calls[1].url).toContain("/api/model-control/models/m1");
    expect(calls[1].init?.method).toBe("PATCH");
    expect(calls[2].url).toContain("/api/model-control/embedding-config");
    expect(calls[3].init?.method).toBe("PUT");
    expect(JSON.parse(String(calls[3].init?.body))).toEqual({ max_inputs: 64 });
    expect(calls[4].url).toContain("/api/model-control/routing-groups");
    expect(JSON.parse(String(calls[4].init?.body))).toMatchObject({ purpose: "embedding" });
  });

  test("usage CSV and request/report options include protocol/tenant/key filters", async () => {
    const url = usageCsvUrl({ protocol: "openai-embeddings", tenant_id: "t1", key_id: "k1" });
    expect(url).toContain("protocol=openai-embeddings");
    expect(url).toContain("tenant_id=t1");
    expect(url).toContain("key_id=k1");
    const seen: string[] = [];
    vi.stubGlobal(
      "fetch",
      vi.fn(async (fetchUrl: string) => {
        seen.push(fetchUrl);
        return { ok: true, json: async () => ({ requests: [], total: 0, limit: 10, offset: 0, summary: {} }) } as Response;
      })
    );
    await listUsageRequests({ protocol: "openai-embeddings", tenant_id: "t1", key_id: "k1" });
    expect(seen[0]).toContain("/api/model-control/usage/requests?");
    expect(seen[0]).toContain("protocol=openai-embeddings");
    expect(seen[0]).toContain("tenant_id=t1");
    expect(seen[0]).toContain("key_id=k1");
  });
});
