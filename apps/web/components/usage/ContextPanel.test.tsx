// @vitest-environment jsdom

import { render, waitFor } from "@testing-library/react";
import { beforeEach, expect, test, vi } from "vitest";

import { fetchUsageContext } from "@/lib/model-control-api";
import { ContextPanel } from "./ContextPanel";

vi.mock("@/lib/model-control-api", () => ({
  fetchUsageContext: vi.fn(),
}));

beforeEach(() => {
  vi.mocked(fetchUsageContext).mockReset();
  vi.mocked(fetchUsageContext).mockResolvedValue({
    agents: [],
    gateway_contexts: [],
    prompts_available: false,
  });
});

test("requests a valid day_start range, not an invalid date", async () => {
  render(<ContextPanel refreshTick={0} active dayStart={6} />);

  await waitFor(() => expect(fetchUsageContext).toHaveBeenCalled());
  const { start } = vi.mocked(fetchUsageContext).mock.calls[0][0] as { start?: string };
  expect(start).toMatch(/^\d{4}-\d{2}-\d{2}T06:00:00$/);
});
