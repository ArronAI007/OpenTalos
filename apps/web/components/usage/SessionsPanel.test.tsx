// @vitest-environment jsdom

import { render, waitFor } from "@testing-library/react";
import { beforeEach, expect, test, vi } from "vitest";

import { fetchUsageSessions } from "@/lib/model-control-api";
import { SessionsPanel } from "./SessionsPanel";

vi.mock("@/lib/model-control-api", () => ({
  fetchUsageSessions: vi.fn(),
}));

const EMPTY = {
  metadata_ready: true,
  summary: {
    sessions: 0,
    tokens: 0,
    total_tokens: 0,
    input_tokens: 0,
    output_tokens: 0,
    cached_tokens: 0,
    cache_write_tokens: 0,
    cost_usd: 0,
    active_seconds: 0,
    projects: 0,
    unpriced_models: 0,
    unpriced_requests: 0,
  },
  filters: { agents: [], models: [], projects: [] },
  daily: [],
  hourly: [],
  models: [],
  projects: [],
  sessions: [],
  total: 0,
  shape: [],
  skills: [],
  tools: [],
  tool_series: [],
};

beforeEach(() => {
  vi.mocked(fetchUsageSessions).mockReset();
  vi.mocked(fetchUsageSessions).mockResolvedValue(EMPTY);
});

test("inactive tab never refreshes", async () => {
  const { rerender } = render(<SessionsPanel refreshTick={0} active={false} />);
  rerender(<SessionsPanel refreshTick={5} active={false} />);

  expect(fetchUsageSessions).not.toHaveBeenCalled();
});

test("active tab refreshes on every tick", async () => {
  const { rerender } = render(<SessionsPanel refreshTick={0} active />);
  await waitFor(() => expect(fetchUsageSessions).toHaveBeenCalledTimes(1));

  rerender(<SessionsPanel refreshTick={1} active />);
  await waitFor(() => expect(fetchUsageSessions).toHaveBeenCalledTimes(2));
});
