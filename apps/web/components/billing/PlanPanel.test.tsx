// @vitest-environment jsdom

import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, expect, test, vi } from "vitest";

import { PlanPanel } from "./PlanPanel";
import type { BillingPrincipal } from "@/lib/billing-api";
import {
  archivePlan,
  assignTenantPlan,
  createPlan,
  getGovernanceConfig,
  getTenantDenials,
  getTenantPlan,
  getTenantUsage,
  listPlans,
  saveGovernanceConfig,
  updatePlan,
  type PlanUsage,
} from "@/lib/governance-api";

vi.mock("@/lib/billing-api", () => ({
  listTenants: vi.fn(async () => ({
    tenants: [
      { id: "t1", name: "Tenant A", status: "active", currency: "USD" },
      { id: "t2", name: "Tenant B", status: "active", currency: "USD" },
    ],
  })),
}));

vi.mock("@/lib/governance-api", () => ({
  archivePlan: vi.fn(async () => ({ id: "p1", status: "archived" })),
  assignTenantPlan: vi.fn(async () => ({ tenant_id: "t1", plan: null, assignment: null })),
  createPlan: vi.fn(async () => ({ id: "p1" })),
  getGovernanceConfig: vi.fn(async () => ({ quota_alert_thresholds: [80, 100], stale_lease_seconds: 900 })),
  getTenantDenials: vi.fn(async () => ({ tenant_id: "t1", denials: [], summary: { rate_limit_exceeded: 2 } })),
  getTenantPlan: vi.fn(async () => ({ tenant_id: "t1", plan: null, assignment: null, legacy: true })),
  getTenantUsage: vi.fn(async () => ({
    tenant_id: "t1", period_id: "2026-12", period_start: "2026-12-01T00:00:00+00:00",
    period_end: "2027-01-01T00:00:00+00:00", reset_at: "2027-01-01T00:00:00+00:00",
    plan: {
      id: "p1", code: "pro", name: "Pro", description: "", status: "active", is_default: false,
      allowed_models: ["openai/*"], monthly_requests: 100, monthly_tokens: 10000,
      monthly_cost_micros: 1000000, rpm: 60, tpm: 2000, max_concurrency: 5,
      model_rate_limits: [], overage_mode: "wallet", created_at: "", updated_at: "",
    },
    legacy: false,
    quotas: {
      requests: { limit: 100, used: 12, remaining: 88, percent: 12, overage: 0, overage_mode: "wallet" },
      tokens: { limit: null, used: 500, remaining: null, percent: null, overage: 0, overage_mode: "wallet" },
      cost_micros: { limit: 1000000, used: 1000, remaining: 999000, percent: 0.1, overage: 0, overage_mode: "wallet" },
    },
    in_flight_requests: 1,
    rate_limits: {
      rpm: { limit: 60, used: 3 }, tpm: { limit: 2000, used: 500 },
      max_concurrency: { limit: 5, active: 1 },
    },
    model_rate_limits: [], allowed_models: ["openai/*"],
  })),
  listPlans: vi.fn(async () => [
    {
      id: "p1", code: "pro", name: "Pro", description: "", status: "active", is_default: false,
      allowed_models: ["openai/*"], monthly_requests: 100, monthly_tokens: null,
      monthly_cost_micros: null, rpm: 60, tpm: null, max_concurrency: null,
      model_rate_limits: [], overage_mode: "block", created_at: "", updated_at: "",
    },
    {
      id: "p2", code: "free", name: "Free", description: "", status: "archived", is_default: false,
      allowed_models: [], monthly_requests: 10, monthly_tokens: null,
      monthly_cost_micros: null, rpm: null, tpm: null, max_concurrency: null,
      model_rate_limits: [], overage_mode: "block", created_at: "", updated_at: "",
    },
  ]),
  saveGovernanceConfig: vi.fn(async (input: unknown) => input),
  updatePlan: vi.fn(async () => ({ id: "p1" })),
}));

const memberPrincipal: BillingPrincipal = {
  member: { id: "m1", username: "alice", display_name: "Alice", role: "viewer", status: "active" },
  tenant: { id: "t1", name: "Tenant A", currency: "USD", status: "active" },
  role: "viewer",
  permissions: ["billing.read"],
  local: false,
  platform_admin: false,
};

const adminPrincipal: BillingPrincipal = {
  ...memberPrincipal,
  member: { ...memberPrincipal.member, role: "owner", username: "owner" },
  role: "owner",
  permissions: ["billing.read", "billing.manage", "platform.manage"],
  local: true,
  platform_admin: true,
};

beforeEach(() => {
  vi.clearAllMocks();
});

test("tenant viewer sees plan quotas, rate limits and denial summary", async () => {
  render(<PlanPanel principal={memberPrincipal} />);
  expect(await screen.findByText("当前套餐与配额")).toBeTruthy();
  await waitFor(() => expect(screen.getByText(/Pro（pro）/)).toBeTruthy());
  expect(screen.getByText(/已用 12 \/ 100/)).toBeTruthy();
  expect(screen.getByText(/剩余 88/)).toBeTruthy();
  expect(screen.getByText(/RPM：3 \/ 60/)).toBeTruthy();
  expect(screen.getByText(/rate_limit_exceeded=2/)).toBeTruthy();
  expect(screen.getByText(/允许模型：openai\/\*/)).toBeTruthy();
  expect(screen.queryByText("套餐管理")).toBeNull();
  expect(listPlans).not.toHaveBeenCalled();
  expect(getGovernanceConfig).not.toHaveBeenCalled();
  expect(getTenantDenials).toHaveBeenCalled();
  expect(getTenantPlan).toHaveBeenCalledWith("t1");
  expect(getTenantUsage).toHaveBeenCalledWith("t1");
});

test("platform admin creates/updates/archives plans, assigns tenant and saves config", async () => {
  render(<PlanPanel principal={adminPrincipal} />);
  expect(await screen.findByText("套餐管理")).toBeTruthy();
  await userEvent.type(screen.getByLabelText("套餐编码"), "starter");
  await userEvent.type(screen.getByLabelText("套餐名称"), "Starter");
  await userEvent.type(screen.getByLabelText("允许模型"), "openai/*");
  await userEvent.type(screen.getByLabelText("月度请求"), "1000");
  await userEvent.type(screen.getByLabelText("RPM"), "60");
  await userEvent.click(screen.getByText("创建套餐"));
  await waitFor(() => expect(createPlan).toHaveBeenCalled());
  expect(createPlan).toHaveBeenCalledWith(expect.objectContaining({
    code: "starter", name: "Starter", allowed_models: ["openai/*"],
    monthly_requests: 1000, rpm: 60, overage_mode: "block",
  }));
  await userEvent.click(screen.getAllByText("编辑")[0]);
  await userEvent.click(screen.getByText("更新套餐"));
  await waitFor(() => expect(updatePlan).toHaveBeenCalledWith("p1", expect.objectContaining({ name: "Pro" })));
  await userEvent.click(screen.getAllByText("归档")[0]);
  await waitFor(() => expect(archivePlan).toHaveBeenCalledWith("p1"));
  await userEvent.selectOptions(screen.getByLabelText("分配套餐"), "p1");
  await userEvent.type(screen.getByLabelText("分配原因"), "upgrade");
  await userEvent.click(screen.getByText("保存分配"));
  await waitFor(() => expect(assignTenantPlan).toHaveBeenCalledWith("t1", "p1", "upgrade"));
  await userEvent.clear(screen.getByLabelText("告警阈值"));
  await userEvent.type(screen.getByLabelText("告警阈值"), "70,90,100");
  await userEvent.click(screen.getByText("保存治理配置"));
  await waitFor(() => expect(saveGovernanceConfig).toHaveBeenCalledWith({
    quota_alert_thresholds: [70, 90, 100], stale_lease_seconds: 900,
  }));
});

test("legacy empty state and API errors are explained", async () => {
  vi.mocked(getTenantPlan).mockResolvedValueOnce({
    tenant_id: "t1", plan: null, assignment: null, legacy: true,
  });
  const legacyUsage: PlanUsage = {
    tenant_id: "t1", period_id: "2026-12", period_start: "2026-12-01T00:00:00+00:00",
    period_end: "2027-01-01T00:00:00+00:00", reset_at: "2027-01-01T00:00:00+00:00",
    plan: null, legacy: true, in_flight_requests: 0,
    quotas: {
      requests: { limit: null, used: 0, remaining: null, percent: null, overage: 0, overage_mode: null },
      tokens: { limit: null, used: 0, remaining: null, percent: null, overage: 0, overage_mode: null },
      cost_micros: { limit: null, used: 0, remaining: null, percent: null, overage: 0, overage_mode: null },
    },
    rate_limits: {
      rpm: { limit: null, used: 0 }, tpm: { limit: null, used: 0 },
      max_concurrency: { limit: null, active: 0 },
    },
    model_rate_limits: [], allowed_models: [],
  };
  vi.mocked(getTenantUsage).mockResolvedValueOnce(legacyUsage);
  const { unmount } = render(<PlanPanel principal={memberPrincipal} />);
  expect(await screen.findByText(/当前未分配套餐，沿用既有 Key 与钱包规则/)).toBeTruthy();
  unmount();
  vi.mocked(createPlan).mockRejectedValueOnce(new Error("plan_code_conflict: plan code already exists"));
  render(<PlanPanel principal={adminPrincipal} />);
  await screen.findByText("套餐管理");
  await userEvent.type(screen.getByLabelText("套餐编码"), "dup");
  await userEvent.type(screen.getByLabelText("套餐名称"), "Dup");
  await userEvent.click(screen.getByText("创建套餐"));
  expect(await screen.findByText(/plan_code_conflict/)).toBeTruthy();
});
