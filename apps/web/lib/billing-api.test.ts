import { afterEach, describe, expect, test, vi } from "vitest";

import {
  closePeriod,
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
