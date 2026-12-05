// @vitest-environment jsdom

import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, expect, test, vi } from "vitest";

import {
  getSessionCapabilities,
  listTaskSessions,
  streamSessionEvents,
} from "@/lib/session-api";
import { SessionMonitor } from "./SessionMonitor";

vi.mock("@/lib/session-api", () => ({
  listTaskSessions: vi.fn(),
  streamSessionEvents: vi.fn(),
  getSessionCapabilities: vi.fn(),
  updateSessionCapability: vi.fn(),
  cancelSession: vi.fn(),
}));

beforeEach(() => {
  vi.mocked(listTaskSessions).mockReset();
  vi.mocked(streamSessionEvents).mockReset();
  vi.mocked(getSessionCapabilities).mockReset();
});

test("shows live session status and expands usage details", async () => {
  vi.mocked(listTaskSessions).mockResolvedValue([
    {
      id: "session-1",
      task_id: "task-1",
      agent_id: "react",
      status: "running",
      current_turn_id: "turn-1",
      created_at: "2026-12-05T10:00:00Z",
      updated_at: "2026-12-05T10:00:01Z",
      ended_at: null,
      error: null,
      metadata: null,
      usage: {
        currency: "USD",
        totals: {
          input_tokens: 1200,
          output_tokens: 300,
          cached_tokens: 100,
          reasoning_tokens: 20,
          total_tokens: 1500,
          cost_usd: 0.0123,
          cost_currency: "USD",
          requests: 2,
        },
        breakdown: [],
      },
    },
  ]);
  vi.mocked(getSessionCapabilities).mockResolvedValue([
    {
      id: "shell",
      kind: "tool",
      risk: "high",
      enabled: false,
      approval: "never",
      sandbox: "required",
      source: "user",
    },
  ]);
  vi.mocked(streamSessionEvents).mockImplementation(
    async (_id, _after, onEvent) => {
      onEvent({
        id: "event-1",
        session_id: "session-1",
        sequence: 1,
        turn_id: "turn-1",
        agent_run_id: null,
        request_id: null,
        type: "tool.started",
        payload: { name: "shell" },
        created_at: "2026-12-05T10:00:02Z",
      });
    }
  );

  render(<SessionMonitor taskId="task-1" />);

  expect(await screen.findByText("运行中")).toBeInTheDocument();
  expect(screen.getByText(/tokens/)).toBeInTheDocument();
  await userEvent.click(screen.getByRole("button", { name: /Session/ }));
  expect(screen.getByText("输入")).toBeInTheDocument();
  expect(await screen.findByText("工具开始")).toBeInTheDocument();
  expect(screen.getAllByText(/shell/).length).toBeGreaterThan(0);
});
