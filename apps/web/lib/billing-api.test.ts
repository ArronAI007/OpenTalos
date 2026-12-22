import { afterEach, describe, expect, test, vi } from "vitest";

import {
  clearBillingToken,
  closePeriod,
  createTenant,
  getBillingToken,
  listAudit,
  login,
  logout,
  reconcile,
  saveAllowanceRules,
  saveConfig,
  updateInvoice,
  updateMember,
  confirmOrder,
  createMember,
  createOrder,
  exportStatementUrl,
  formatMicros,
  getPrincipal,
  grantAllowance,
  refundOrder,
  savePrice,
  toMicros,
} from "@/lib/billing-api";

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

describe("billing-api client", () => {
  test("micros conversion and formatting", () => {
    expect(toMicros(1.5)).toBe(1_500_000);
    expect(formatMicros(2_500_000, "USD")).toBe("USD 2.5000");
  });

  test("auth/principal and member creation use billing endpoints", async () => {
    const calls = stubFetch({ role: "owner", permissions: [], local: true });
    await getPrincipal();
    await createMember({ username: "alice", password: "secret1", role: "admin" });
    expect(calls[0].url).toContain("/api/billing/auth/me");
    expect(calls[1].url).toContain("/api/billing/members");
    expect(calls[1].init?.method).toBe("POST");
  });

  test("wallet, pricing and order endpoints include JSON bodies", async () => {
    const calls = stubFetch({ ok: true });
    await grantAllowance({ kind: "amount", total_micros: 1000 });
    await savePrice("openai/gpt-4o", { input_per_mtok_micros: 1_000_000 });
    await createOrder({ amount_micros: 2_000_000, method: "manual" });
    await confirmOrder("o1", { external_txn_id: "txn", amount_micros: 2_000_000 });
    await refundOrder("o1", { amount_micros: 1_000_000, reason: "refund" });
    await closePeriod("2026-12");
    expect(JSON.parse(String(calls[0].init?.body))).toEqual({ kind: "amount", total_micros: 1000 });
    expect(calls[1].url).toContain("/prices/openai%2Fgpt-4o");
    expect(calls[2].url).toContain("/orders");
    expect(exportStatementUrl("s1", "csv")).toContain("/api/billing/statements/s1/export?format=csv");
  });

  test("API errors surface server detail", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(async () => ({
        ok: false,
        status: 400,
        json: async () => ({ detail: "pricing_missing: model is not priced" }),
      }) as Response)
    );
    await expect(closePeriod("bad")).rejects.toThrow("pricing_missing");
  });
});


describe("billing session token handling", () => {
  test("login stores token and subsequent requests attach Authorization header", async () => {
    const calls = stubFetch({ token: "tok-1", member: { username: "alice" }, tenant: { id: "t1" } });
    await login("alice", "secret1");
    expect(getBillingToken()).toBe("tok-1");
    await listAudit();
    const headers = calls[1].init?.headers as Record<string, string>;
    expect(headers.Authorization).toBe("Bearer tok-1");
  });

  test("logout clears stored token", async () => {
    stubFetch({ token: "tok-1", member: {}, tenant: {} });
    await login("alice", "secret1");
    stubFetch({ ok: true });
    await logout();
    expect(getBillingToken()).toBeNull();
  });

  test("new extended endpoints use expected paths and methods", async () => {
    const calls = stubFetch({ ok: true });
    await createTenant({ name: "T", owner_username: "o", owner_password: "secret1" });
    await updateMember("m1", { role: "admin" });
    await updateInvoice("i1", { status: "issued" });
    await saveAllowanceRules([{ rule_id: "r1", kind: "amount", amount_micros: 1 }]);
    await reconcile({ channel: "manual", rows: [], period_start: "a", period_end: "b" });
    await saveConfig({ billing_timezone: "Asia/Shanghai" });
    await listAudit();
    expect(calls[0].url).toContain("/api/billing/tenants");
    expect(calls[1].url).toContain("/api/billing/members/m1");
    expect(calls[2].url).toContain("/api/billing/invoices/i1");
    expect(calls[3].url).toContain("/api/billing/allowances/rules");
    expect(calls[4].url).toContain("/api/billing/reconciliation");
    expect(calls[5].url).toContain("/api/billing/config");
    expect(calls[6].url).toContain("/api/billing/audit");
  });
});
