// @vitest-environment jsdom

import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { expect, test, vi } from "vitest";

import { ModelControlPlane } from "./ModelControlPlane";
import { saveEmbeddingConfig, updateControlPlaneModel } from "@/lib/model-control-api";

const account = {
  id: "a1", created_at: "", updated_at: "", provider: "openai", name: "Primary",
  backend: "openai-compatible" as const, base_url: "https://example.test/v1",
  api_key_masked: "sk-****", proxy_url: null, enabled: true, model_count: 2,
};
const models = [
  {
    id: "m1", account_id: "a1", provider: "openai", account_name: "Primary",
    model_id: "gpt-4o", display_name: "GPT-4o", protocol: "openai-chat",
    purpose: "chat", context_window: 128000, supports_tools: true,
    supports_thinking: false, supports_vision: false, source: "provider", fetched_at: "",
  },
  {
    id: "m2", account_id: "a1", provider: "openai", account_name: "Primary",
    model_id: "text-embedding-3-small", display_name: "Embedding",
    protocol: "openai-embedding", purpose: "embedding", context_window: null,
    supports_tools: false, supports_thinking: false, supports_vision: false,
    source: "provider", fetched_at: "",
  },
];

vi.mock("next/link", () => ({
  default: ({ href, children, ...props }: { href: string; children: React.ReactNode }) => (
    <a href={href} {...props}>{children}</a>
  ),
}));
vi.mock("@/lib/m7-api", () => ({ listSubscriptions: vi.fn(async () => []) }));
vi.mock("@/lib/settings-api", () => ({
  getAppSettings: vi.fn(async () => ({
    provider_in_model_names: false, bare_model_ids: false, provider_first: false,
    model_card_details: "full",
  })),
}));
vi.mock("./ProviderIcon", () => ({ ProviderIcon: () => <span /> }));
vi.mock("@/lib/model-control-api", async (importOriginal) => {
  const actual = await importOriginal<typeof import("@/lib/model-control-api")>();
  return {
    ...actual,
    listModelControlPresets: vi.fn(async () => []),
    listProviderAccounts: vi.fn(async () => [account]),
    listControlPlaneModels: vi.fn(async () => models),
    listControlPlaneProfiles: vi.fn(async () => []),
    listRoutingGroups: vi.fn(async () => []),
    listQuotaSnapshots: vi.fn(async () => []),
    fetchUsageSummary: vi.fn(async () => ({
      requests: 0, input_tokens: 0, output_tokens: 0, cached_tokens: 0,
      reasoning_tokens: 0, total_tokens: 0, cost_usd: 0, currency: "USD",
      accounts: [], providers: [], clients: [], contexts: [],
    })),
    listDefaultModels: vi.fn(async () => ({
      chat: null,
      embedding: {
        account_id: "a1", provider: "openai", account_name: "Primary",
        backend: "openai-compatible", base_url: "", proxy_url: null,
        model_id: "text-embedding-3-small", display_name: "Embedding",
        protocol: "openai-embedding", purpose: "embedding", selection: "manual",
      },
    })),
    listModelPrices: vi.fn(async () => ({ prices: [], currency: "USD" })),
    getOtlpSettings: vi.fn(async () => ({
      enabled: false, endpoint: null, headers_json: null, batch_size: 100,
      last_export_at: null, updated_at: "",
    })),
    getEmbeddingConfig: vi.fn(async () => ({
      max_inputs: 128, max_chars_per_input: 32000, max_total_chars: 256000,
    })),
    listAccountHealth: vi.fn(async () => []),
    updateControlPlaneModel: vi.fn(async (id: string, input: Record<string, unknown>) => ({
      ...(models.find((m) => m.id === id) ?? models[0]), ...input,
    })),
    saveEmbeddingConfig: vi.fn(async (input: Record<string, unknown>) => ({
      max_inputs: 64, max_chars_per_input: 32000, max_total_chars: 256000,
      ...input,
    })),
  };
});

test("model control plane shows purposes, toggles model purpose and saves embedding limits", async () => {
  render(<ModelControlPlane />);
  expect(await screen.findByText("Embedding 全局上限")).toBeTruthy();
  expect(screen.getAllByText("Embedding").length).toBeGreaterThan(0);
  expect(screen.getAllByText("Chat").length).toBeGreaterThan(0);
  const embeddingSelect = screen.getByLabelText("Embedding 默认模型") as HTMLSelectElement;
  const optionLabels = Array.from(embeddingSelect.options).map((option) => option.textContent);
  expect(optionLabels.join(" ")).toContain("text-embedding-3-small");
  expect(optionLabels.join(" ")).not.toContain("gpt-4o");
  await userEvent.click(screen.getByLabelText("切换模型用途：gpt-4o"));
  await waitFor(() => expect(updateControlPlaneModel).toHaveBeenCalledWith("m1", { purpose: "embedding" }));
  const input = screen.getByLabelText("最大输入条数");
  await userEvent.clear(input);
  await userEvent.type(input, "64");
  await userEvent.click(screen.getByText("保存 Embedding 上限"));
  await waitFor(() => expect(saveEmbeddingConfig).toHaveBeenCalledWith({
    max_inputs: 64, max_chars_per_input: 32000, max_total_chars: 256000,
  }));
  expect(await screen.findByText("已保存")).toBeTruthy();
});
