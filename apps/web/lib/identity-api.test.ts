import { afterEach, describe, expect, test, vi } from "vitest";

import { clearBillingToken, setBillingToken } from "@/lib/billing-api";
import {
  bulkRevokeKeys,
  createIssuer,
  createShortKey,
  exchangeToken,
  getIdentityConfig,
  getOIDCConfig,
  identityAuditExportUrl,
  listShortKeys,
  queryIdentityAudit,
  revokeIssuer,
  rotateShortKey,
  saveLoginPolicy,
  saveOIDCConfig,
  startOIDCLogin,
} from "@/lib/identity-api";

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

describe("identity-api client", () => {
  test("OIDC config, policy and login endpoints send credentials and bearer headers", async () => {
    setBillingToken("tok-identity");
    const calls = stubFetch({ provider: null, enabled: false });
    await getOIDCConfig("tenant-1");
    await saveOIDCConfig({ name: "Corp", issuer: "https://idp.test", client_id: "c" });
    await saveLoginPolicy({ enforce_sso: true }, "tenant-1");
    await startOIDCLogin("tenant-1", "/billing");
    await getIdentityConfig();
    expect(calls[0].url).toContain("/api/identity/oidc/config?tenant_id=tenant-1");
    expect(calls[1].init?.method).toBe("PUT");
    expect(JSON.parse(String(calls[1].init?.body))).toMatchObject({ name: "Corp" });
    expect(calls[2].url).toContain("/api/identity/oidc/login-policy?tenant_id=tenant-1");
    expect(calls[3].url).toContain("/api/identity/oidc/start");
    expect((calls[3].init?.headers as Record<string, string>).Authorization).toBe("Bearer tok-identity");
    expect(calls[0].init?.credentials).toBe("include");
    expect(calls[4].url).toContain("/api/identity/config");
  });

  test("issuer and short key operations use expected methods and filters", async () => {
    const calls = stubFetch({ keys: [], issuers: [] });
    await createIssuer({ name: "ci", max_ttl_seconds: 3600 });
    await revokeIssuer("issuer-1", true);
    await listShortKeys({ state: "active", source: "issuer", issuer_id: "issuer-1" });
    await createShortKey({ name: "k", ttl_seconds: 900 });
    await rotateShortKey("key-1", 120);
    await bulkRevokeKeys({ source: "oidc" });
    expect(calls[0].url).toContain("/api/identity/issuers");
    expect(calls[0].init?.method).toBe("POST");
    expect(calls[1].url).toContain("/api/identity/issuers/issuer-1?cascade=true");
    expect(calls[2].url).toContain("state=active");
    expect(calls[2].url).toContain("source=issuer");
    expect(calls[2].url).toContain("issuer_id=issuer-1");
    expect(calls[4].url).toContain("/api/identity/keys/key-1/rotate");
    expect(JSON.parse(String(calls[4].init?.body))).toEqual({ grace_seconds: 120 });
    expect(calls[5].url).toContain("/api/identity/keys/bulk-revoke");
  });

  test("audit query/export and token exchange", async () => {
    const calls = stubFetch({ audit: [], total: 0, key: "ok_short", id: "k1" });
    await queryIdentityAudit({ action: "login.sso", result: "ok" });
    await exchangeToken({ subject_token: "jwt", ttl_seconds: 300 });
    expect(calls[0].url).toContain("/api/identity/audit?action=login.sso&result=ok");
    expect(calls[1].url).toContain("/api/identity/token/exchange");
    expect(JSON.parse(String(calls[1].init?.body))).toMatchObject({ subject_token: "jwt", ttl_seconds: 300 });
    const url = identityAuditExportUrl("csv", { action: "login.sso" });
    expect(url).toContain("/api/identity/audit/export?format=csv&action=login.sso");
  });

  test("API errors surface server detail", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(async () => ({
        ok: false,
        status: 403,
        json: async () => ({ detail: "admin_scope_denied: admins cannot issue admin scopes" }),
      }) as Response)
    );
    await expect(createShortKey({ scopes: ["admin.keys"] })).rejects.toThrow("admin_scope_denied");
  });
});
