import { expect, test, vi } from "vitest";

import {
  fetchUsageReport,
  fetchUsageSummary,
  listProviderAccounts,
  listQuotaHistory,
} from "./model-control-api";
import { fetchGatewayUsage } from "./gateway-api";
import { ensureUsageOverview, refreshUsageOverview } from "./usage-cache";

vi.mock("./model-control-api", () => ({
  fetchUsageReport: vi.fn(),
  fetchUsageSummary: vi.fn(),
  listProviderAccounts: vi.fn(),
  listQuotaHistory: vi.fn(),
}));
vi.mock("./gateway-api", () => ({ fetchGatewayUsage: vi.fn() }));

const quota = {
  id: "q1",
  account_id: "a1",
  window_name: "balance:CNY",
  remaining: 10,
  limit_value: 100,
  unit: "CNY",
  reset_at: null,
  read_at: "2026-12-09T12:00:00",
};

test("prefetches once and merges incremental quota refreshes", async () => {
  vi.mocked(fetchUsageSummary).mockResolvedValue({} as never);
  vi.mocked(fetchGatewayUsage).mockResolvedValue({} as never);
  vi.mocked(listProviderAccounts).mockResolvedValue([]);
  vi.mocked(fetchUsageReport).mockResolvedValue({ daily_series: [] } as never);
  vi.mocked(listQuotaHistory)
    .mockResolvedValueOnce([quota])
    .mockResolvedValueOnce([{ ...quota, id: "q2", read_at: "2026-12-10T12:00:00" }]);

  const first = await ensureUsageOverview();
  expect(first.quotaHistory).toHaveLength(1);
  expect(vi.mocked(listQuotaHistory)).toHaveBeenLastCalledWith({ limit: 500 });

  const refreshed = await refreshUsageOverview();
  expect(refreshed.quotaHistory.map((item) => item.id)).toEqual(["q2", "q1"]);
  expect(vi.mocked(listQuotaHistory)).toHaveBeenLastCalledWith({ limit: 50 });
});
