// @vitest-environment jsdom

import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, expect, test, vi } from "vitest";

import { EnterpriseIdentityPanel } from "./EnterpriseIdentityPanel";
import {
  createIssuer,
  getIdentityConfig,
  getLoginPolicy,
  getOIDCConfig,
  listExternalIdentities,
  listIssuers,
  listShortKeys,
  listExpiringKeys,
  queryIdentityAudit,
  saveOIDCConfig,
} from "@/lib/identity-api";

vi.mock("@/lib/identity-api", () => ({
  bindIdentity: vi.fn(),
  bulkRevokeKeys: vi.fn(async () => ({ revoked: 0, ids: [] })),
  createIssuer: vi.fn(async () => ({ id: "iss-1", name: "ci-issuer", key_prefix: "ok_issuer_", max_ttl_seconds: 3600, status: "active", cascade_derived: true, allowed_models: [], allowed_scopes: [], limits: {}, created_at: "2026-01-01", key: "ok_issuer_secret" })),
  createShortKey: vi.fn(async () => ({ id: "k-1", name: "short-key", key_prefix: "ok_", status: "active", scopes: [], allowed_models: [], key: "ok_short_secret" })),
  getIdentityConfig: vi.fn(async () => ({
    short_key_default_ttl_seconds: 900, short_key_max_ttl_seconds: 86400,
    oidc_session_recheck_seconds: 300, oidc_clock_skew_seconds: 60,
    short_key_expiry_notice_seconds: 3600, local_admin_fallback_enabled: true,
    token_exchange_max_per_minute: 60, jwks_cache_ttl_seconds: 3600,
    token_exchange_require_jti: true, short_key_allow_admin_scopes: false,
    short_key_expires_inflight: false,
  })),
  getLoginPolicy: vi.fn(async () => ({
    allow_local_password: true, allow_local_admin_fallback: true, enforce_sso: false,
    session_recheck_seconds: 300, session_ttl_seconds: null, recheck_strict: false,
  })),
  getOIDCConfig: vi.fn(async () => ({ tenant_id: "t1", enabled: false, provider: null })),
  identityAuditExportUrl: (format: string) => `http://localhost:8400/api/identity/audit/export?format=${format}`,
  listExpiringKeys: vi.fn(async () => []),
  listExternalIdentities: vi.fn(async () => []),
  listIssuers: vi.fn(async () => []),
  listShortKeys: vi.fn(async () => []),
  queryIdentityAudit: vi.fn(async () => ({ audit: [], total: 0 })),
  revokeIssuer: vi.fn(async () => ({ ok: true, revoked_keys: 1 })),
  revokeShortKey: vi.fn(async () => ({ ok: true })),
  rotateShortKey: vi.fn(async () => ({ id: "k-2", key: "ok_rotated" })),
  saveIdentityConfig: vi.fn(async (input: unknown) => input),
  saveLoginPolicy: vi.fn(async (input: unknown) => input),
  saveOIDCConfig: vi.fn(async () => ({ tenant_id: "t1", enabled: true, provider: { client_secret_set: true } })),
  unbindIdentity: vi.fn(),
  updateIssuer: vi.fn(),
}));

beforeEach(() => {
  vi.clearAllMocks();
});

test("renders identity sections and saves OIDC configuration", async () => {
  render(<EnterpriseIdentityPanel />);
  expect(await screen.findByText("OIDC / 企业 SSO 配置")).toBeTruthy();
  await screen.findByText("登录策略与会话回查");
  expect(screen.getByText("签发者密钥")).toBeTruthy();
  expect(screen.getByText("短时 Key")).toBeTruthy();
  expect(screen.getByText("成员外部身份绑定")).toBeTruthy();
  expect(getOIDCConfig).toHaveBeenCalled();
  await userEvent.type(screen.getByLabelText("OIDC 名称"), "Corp SSO");
  await userEvent.type(screen.getByLabelText("Issuer"), "https://idp.test");
  await userEvent.type(screen.getByLabelText("Client ID"), "opentalos");
  await userEvent.click(screen.getByText("保存 OIDC 配置"));
  await waitFor(() => expect(saveOIDCConfig).toHaveBeenCalled());
  expect(saveOIDCConfig).toHaveBeenCalledWith(expect.objectContaining({
    name: "Corp SSO", issuer: "https://idp.test", client_id: "opentalos",
  }));
});

test("creates issuer and shows one-time plaintext", async () => {
  render(<EnterpriseIdentityPanel />);
  await screen.findByText("签发者密钥");
  await userEvent.click(screen.getByText("创建签发者"));
  await waitFor(() => expect(createIssuer).toHaveBeenCalled());
  expect(await screen.findByText(/签发者明文（仅显示一次）/)).toBeTruthy();
  expect(screen.getByText(/ok_issuer_secret/)).toBeTruthy();
  expect(getIdentityConfig).toHaveBeenCalled();
  expect(getLoginPolicy).toHaveBeenCalled();
  expect(listExternalIdentities).toHaveBeenCalled();
  expect(listIssuers).toHaveBeenCalled();
  expect(listShortKeys).toHaveBeenCalled();
  expect(listExpiringKeys).toHaveBeenCalled();
  expect(queryIdentityAudit).toHaveBeenCalled();
});
