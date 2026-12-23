import { afterEach, describe, expect, test, vi } from "vitest";

import { clearBillingToken, setBillingToken } from "@/lib/billing-api";
import {
  createPolicy,
  createRule,
  getGuardrailConfig,
  getProvider,
  guardrailEventsExportUrl,
  listGuardrailEvents,
  listPolicies,
  saveGuardrailConfig,
  saveProvider,
  saveTemplate,
  testGuardrail,
} from "@/lib/guardrails-api";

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

describe("guardrails-api client", () => {
  test("policy/rule/template/provider/config calls use expected methods and auth", async () => {
    setBillingToken("guard-token");
    const calls = stubFetch({ ok: true, policies: [], template: null });
    await listPolicies();
    await createPolicy({ name: "P", stage: "request" });
    await createRule("p1", { name: "R", category: "hate", match_type: "builtin", action: "block" });
    await saveTemplate({ name: "T", rules: [] });
    await getProvider();
    await saveProvider({ provider_name: "M" });
    await getGuardrailConfig();
    await saveGuardrailConfig({ max_scan_chars: 5000 });
    expect(calls[0].url).toContain("/api/guardrails/policies");
    expect(calls[0].init?.credentials).toBe("include");
    expect((calls[0].init?.headers as Record<string, string>).Authorization).toBe("Bearer guard-token");
    expect(calls[1].init?.method).toBe("POST");
    expect(calls[2].url).toContain("/api/guardrails/policies/p1/rules");
    expect(calls[3].url).toContain("/api/guardrails/template");
    expect(calls[3].init?.method).toBe("PUT");
    expect(calls[4].url).toContain("/api/guardrails/provider");
    expect(calls[5].init?.method).toBe("PUT");
    expect(calls[6].url).toContain("/api/guardrails/config");
    expect(calls[7].init?.method).toBe("PUT");
    expect(JSON.parse(String(calls[7].init?.body))).toEqual({ max_scan_chars: 5000 });
  });

  test("test/events/export endpoints and error detail", async () => {
    const calls = stubFetch({ decision: "allow", provider_used: false, provider_error: null, hits: [], warnings: [], redacted_preview: "hi", events: [], total: 0, summary: {} });
    await testGuardrail({ text: "hi", stage: "request" });
    await listGuardrailEvents({ category: "hate", action: "block", limit: 10 });
    expect(calls[0].url).toContain("/api/guardrails/test");
    expect(calls[0].init?.method).toBe("POST");
    expect(JSON.parse(String(calls[0].init?.body))).toMatchObject({ text: "hi", stage: "request" });
    expect(calls[1].url).toContain("/api/guardrails/events?category=hate&action=block&limit=10");
    expect(guardrailEventsExportUrl("csv", { category: "hate" })).toContain(
      "/api/guardrails/events/export?format=csv&category=hate"
    );
    vi.stubGlobal(
      "fetch",
      vi.fn(async () => ({
        ok: false, status: 400,
        json: async () => ({ detail: "invalid_guardrail_rule: invalid regex" }),
      }) as Response)
    );
    await expect(createRule("p1", {})).rejects.toThrow("invalid_guardrail_rule");
  });
});
