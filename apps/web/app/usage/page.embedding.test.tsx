// @vitest-environment jsdom

import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, expect, test, vi } from "vitest";

import UsagePage from "./page";
import { listUsageRequests } from "@/lib/model-control-api";

const embeddingRequest = {
  id: "e1", created_at: "2026-12-22T10:20:30", finished_at: "2026-12-22T10:20:31",
  model_requested: "text-embedding-3-small", model_resolved: "text-embedding-3-small",
  provider: "openai", account_name: "Primary", stream: false, client: "127.0.0.1",
  client_name: "api", status: "ok", http_status: 200, duration_ms: 10,
  input_tokens: 7, output_tokens: 0, total_tokens: 7, cached_tokens: 0,
  cache_write_tokens: 0, reasoning_tokens: 0, source: "gateway",
  cost_usd: 0.000007, cost_currency: "USD", unpriced: false,
  error: null, routing_trace: null, protocol: "openai-embeddings",
  usage_estimated: true, tenant_id: "t1", key_id: "k1",
};

const report = {
  summary: {
    requests: 1, input_tokens: 7, output_tokens: 0, cached_tokens: 0,
    cache_write_tokens: 0, reasoning_tokens: 0, total_tokens: 7, cost_usd: 0.000007,
    unpriced_requests: 0, duration_ms: 10, timed_output_tokens: 0, cache_hit_rate: 0,
    gateway_requests: 1, session_requests: 0,
  },
  hourly: [], daily: [], heatmap: [], daily_series: [], hourly_series: [], breakdown: [],
  filters: { agents: ["api"], models: ["text-embedding-3-small"] },
};

vi.mock("next/link", () => ({
  default: ({ href, children }: { href: string; children: React.ReactNode }) => <a href={href}>{children}</a>,
}));
vi.mock("@/components/usage/ContextPanel", () => ({ ContextPanel: () => <div /> }));
vi.mock("@/components/usage/SessionsPanel", () => ({ SessionsPanel: () => <div /> }));
vi.mock("@/lib/settings-api", () => ({
  getAppSettings: vi.fn(async () => ({
    day_start: 0, in_uncached: false, language: "zh", number_units: "standard",
    lightweight_mode: false, colorblind_safe: false,
  })),
}));
vi.mock("@/lib/usage-cache", () => ({
  ensureUsageOverview: vi.fn(async () => ({
    controlUsage: null, gatewayUsage: null, accounts: [], quotaHistory: [],
    dailySeries: [], ready: true,
  })),
  getUsageOverviewCache: vi.fn(() => ({
    controlUsage: null, gatewayUsage: null, accounts: [], quotaHistory: [],
    dailySeries: [], ready: true,
  })),
  refreshUsageOverview: vi.fn(async () => ({
    controlUsage: null, gatewayUsage: null, accounts: [], quotaHistory: [],
    dailySeries: [], ready: true,
  })),
}));
vi.mock("@/lib/model-control-api", async (importOriginal) => {
  const actual = await importOriginal<typeof import("@/lib/model-control-api")>();
  return {
    ...actual,
    listQuotaHistory: vi.fn(async () => []),
    refreshProviderQuotas: vi.fn(async () => ({ results: [] })),
    downloadUsageCsv: vi.fn(async () => undefined),
    listUsageRequests: vi.fn(async () => ({
      requests: [embeddingRequest], total: 1, limit: 5, offset: 0,
      summary: report.summary,
    })),
    fetchUsageReport: vi.fn(async () => report),
  };
});

beforeEach(() => {
  vi.clearAllMocks();
});

test("usage page exposes protocol filter and renders embedding estimated/no-output row", async () => {
  render(<UsagePage />);
  const select = await screen.findByLabelText("入口协议");
  expect(screen.getAllByText("估算").length).toBeGreaterThan(0);
  expect(screen.getByText("非流式嵌入")).toBeTruthy();
  await userEvent.selectOptions(select, "openai-embeddings");
  await waitFor(() => expect(listUsageRequests).toHaveBeenCalledWith(
    expect.objectContaining({ protocol: "openai-embeddings" })
  ));
});
