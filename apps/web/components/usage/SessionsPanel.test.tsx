// @vitest-environment jsdom

import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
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

const SESSION_ROW = {
  id: "dsh:session-1",
  session_id: "session-1",
  agent: "DeepSeek Harness",
  source: "dsh",
  title: "DSH 会话",
  project: "opentalos",
  models: ["deepseek-chat"],
  cwd: "/work",
  file: "/work/session.jsonl",
  size_bytes: 1024,
  requests: 3,
  tokens: 150,
  input_tokens: 100,
  output_tokens: 50,
  cached_tokens: 0,
  active_seconds: 60,
  messages: 6,
  user_messages: 3,
  assistant_messages: 3,
  tool_calls: 1,
  started_at: "2026-12-07T10:00:00",
  finished_at: "2026-12-07T10:10:00",
  cost_usd: 0.01,
};

test("sessions without a known CLI cannot copy a resume command", async () => {
  vi.mocked(fetchUsageSessions).mockResolvedValue({
    ...EMPTY,
    summary: { ...EMPTY.summary, sessions: 1, tokens: 150, total_tokens: 150 },
    sessions: [SESSION_ROW],
    total: 1,
  });

  render(<SessionsPanel refreshTick={0} active />);

  await userEvent.click((await screen.findAllByText("DSH 会话"))[0]);

  expect((await screen.findAllByText("该来源暂不支持一键继续")).length).toBeGreaterThan(0);
  for (const button of screen.getAllByRole("button", { name: "❯_" })) {
    expect(button).toBeDisabled();
  }
});
