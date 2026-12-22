import { afterEach, describe, expect, test, vi } from "vitest";

import { clearBillingToken, setBillingToken } from "@/lib/billing-api";
import {
  archivePlan,
  assignTenantPlan,
  createPlan,
  getGovernanceAudit,
  getGovernanceConfig,
  getTenantDenials,
  getTenantPlan,
  getTenantUsage,
  listPlans,
  saveGovernanceConfig,
  updatePlan,
} from "@/lib/governance-api";

afterEach(() => {
  clearBillingToken();
  vi.unstubAllGlobals();
});

function stubFetch(payload: unknown = { ok: true }) {
  const calls: Array<{ url: string; init?: RequestInit }> = [];
  vi.stubGlobal(
    "fetch",
    vi.fn(async (url: string, init?: RequestInit) => {
      calls.push({ url, init });
      return { ok: true, json: async () => payload } as Response;
    })
  );
  return calls;
}

describe("governance-api client", () => {
  test("plan CRUD/assignment endpoints use methods, credentials and bearer token", async () => {
    setBillingToken("tok-gov");
    const calls = stubFetch({ plans: [] });
    await listPlans({ status: "active", limit: 20 });
    await createPlan({ code: "pro", name: "Pro", allowed_models: ["openai/*"] });
    await updatePlan("plan-1", { name: "Pro2" });
    await archivePlan("plan-1");
    await assignTenantPlan("tenant-1", "plan-1", "upgrade");
    await getTenantPlan("tenant-1");
    expect(calls[0].url).toContain("/api/governance/plans?status=active&limit=20");
    expect(calls[1].url).toContain("/api/governance/plans");
    expect(calls[1].init?.method).toBe("POST");
    expect(JSON.parse(String(calls[1].init?.body))).toMatchObject({ code: "pro", name: "Pro" });
    expect(calls[2].url).toContain("/api/governance/plans/plan-1");
    expect(calls[2].init?.method).toBe("PATCH");
    expect(calls[3].url).toContain("/api/governance/plans/plan-1/archive");
    expect(calls[3].init?.method).toBe("POST");
    expect(calls[4].url).toContain("/api/governance/tenants/tenant-1/plan");
    expect(calls[4].init?.method).toBe("PUT");
    expect(JSON.parse(String(calls[4].init?.body))).toEqual({ plan_id: "plan-1", reason: "upgrade" });
    expect(calls[0].init?.credentials).toBe("include");
    expect((calls[0].init?.headers as Record<string, string>).Authorization).toBe("Bearer tok-gov");
    expect((calls[1].init?.headers as Record<string, string>)["Content-Type"]).toBe("application/json");
  });

  test("usage/denials/audit/config endpoints and error details", async () => {
    const calls = stubFetch({ ok: true });
    await getTenantUsage("tenant-1", "2026-01");
    await getTenantDenials("tenant-1", { category: "rate_limit_exceeded", limit: 10 });
    await getGovernanceAudit({ action: "plan.created", include_platform: true });
    await getGovernanceConfig();
    await saveGovernanceConfig({ quota_alert_thresholds: [80, 100] });
    expect(calls[0].url).toContain("/api/governance/tenants/tenant-1/usage?period_id=2026-01");
    expect(calls[1].url).toContain("/api/governance/tenants/tenant-1/denials?category=rate_limit_exceeded&limit=10");
    expect(calls[2].url).toContain("/api/governance/audit?action=plan.created&include_platform=true");
    expect(calls[3].url).toContain("/api/governance/config");
    expect(calls[4].init?.method).toBe("PUT");
    expect(JSON.parse(String(calls[4].init?.body))).toEqual({
      quota_alert_thresholds: [80, 100],
    });
    vi.stubGlobal(
      "fetch",
      vi.fn(async () => ({
        ok: false,
        status: 409,
        json: async () => ({ detail: "plan_code_conflict: plan code already exists" }),
      }) as Response)
    );
    await expect(createPlan({ code: "pro", name: "Pro" })).rejects.toThrow("plan_code_conflict");
  });
});
