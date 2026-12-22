import { API_URL } from "./api";
import { billingAuthHeaders } from "./billing-api";

export interface OIDCProviderConfig {
  id?: string;
  name: string;
  issuer: string;
  client_id: string;
  client_secret?: string;
  client_secret_set?: boolean;
  clear_client_secret?: boolean;
  token_auth_method: "client_secret_basic" | "client_secret_post" | "none";
  scopes: string;
  redirect_uri: string;
  subject_claim: string;
  email_claim: string;
  username_claim: string;
  role_claim: string;
  role_mapping: Array<Record<string, unknown>>;
  max_auto_role: string;
  default_role: string;
  provisioning_mode: "auto_create" | "bind_only" | "reject";
  enabled: boolean;
}

export interface OIDCConfigResponse {
  tenant_id: string;
  enabled: boolean;
  provider: OIDCProviderConfig | null;
}

export interface LoginPolicy {
  tenant_id?: string;
  allow_local_password: boolean;
  allow_local_admin_fallback: boolean;
  enforce_sso: boolean;
  session_recheck_seconds: number;
  session_ttl_seconds: number | null;
  recheck_strict: boolean;
}

export interface ExternalIdentity {
  id: string;
  member_id: string;
  subject: string;
  email?: string | null;
  status: string;
  username?: string | null;
  last_login_at?: string | null;
  last_recheck_at?: string | null;
}

export interface IssuerKey {
  id: string;
  name: string;
  key_prefix: string;
  allowed_models: string[];
  allowed_scopes: string[];
  max_ttl_seconds: number;
  limits: Record<string, number>;
  status: string;
  cascade_derived: boolean;
  created_at: string;
  key?: string;
}

export interface ShortKey {
  id: string;
  name: string;
  key_prefix: string;
  status: string;
  state?: string;
  expires_at?: string | null;
  source?: string;
  issuer_key_id?: string | null;
  scopes: string[];
  allowed_models: string[];
  created_at?: string;
  last_used_at?: string | null;
}

export interface IdentityAuditEvent {
  id: string;
  tenant_id: string | null;
  actor_type: string;
  actor_member_id: string | null;
  actor_label: string | null;
  action: string;
  target_type: string | null;
  target_id: string | null;
  result: string;
  reason: string | null;
  client_ip: string | null;
  details: Record<string, unknown>;
  created_at: string;
}

export interface IdentityConfig {
  short_key_default_ttl_seconds: number;
  short_key_max_ttl_seconds: number;
  oidc_session_recheck_seconds: number;
  oidc_clock_skew_seconds: number;
  short_key_expiry_notice_seconds: number;
  local_admin_fallback_enabled: boolean;
  token_exchange_max_per_minute: number;
  jwks_cache_ttl_seconds: number;
  token_exchange_require_jti: boolean;
  short_key_allow_admin_scopes: boolean;
  short_key_expires_inflight: boolean;
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await fetch(`${API_URL}/api/identity${path}`, {
    ...init,
    credentials: "include",
    headers: {
      "Content-Type": "application/json",
      ...billingAuthHeaders(),
      ...(init?.headers ?? {}),
    },
    cache: "no-store",
  });
  if (!response.ok) {
    let message = `请求失败（${response.status}）`;
    try {
      const payload = (await response.json()) as { detail?: unknown };
      if (typeof payload.detail === "string") message = payload.detail;
    } catch {
      // ignore
    }
    throw new Error(message);
  }
  return (await response.json()) as T;
}

export const getOIDCConfig = (tenantId?: string) =>
  request<OIDCConfigResponse>(`/oidc/config${tenantId ? `?tenant_id=${encodeURIComponent(tenantId)}` : ""}`);
export const saveOIDCConfig = (config: Partial<OIDCProviderConfig>, tenantId?: string) =>
  request<OIDCConfigResponse>(`/oidc/config${tenantId ? `?tenant_id=${encodeURIComponent(tenantId)}` : ""}`, {
    method: "PUT",
    body: JSON.stringify(config),
  });
export const getLoginPolicy = (tenantId?: string) =>
  request<LoginPolicy>(`/oidc/login-policy${tenantId ? `?tenant_id=${encodeURIComponent(tenantId)}` : ""}`);
export const saveLoginPolicy = (policy: Partial<LoginPolicy>, tenantId?: string) =>
  request<LoginPolicy>(`/oidc/login-policy${tenantId ? `?tenant_id=${encodeURIComponent(tenantId)}` : ""}`, {
    method: "PUT",
    body: JSON.stringify(policy),
  });
export const getOIDCStatus = (tenantId?: string) =>
  request<{ enabled: boolean; provider_name: string | null; start_url: string }>(
    `/oidc/status${tenantId ? `?tenant_id=${encodeURIComponent(tenantId)}` : ""}`
  );
export const startOIDCLogin = (tenantId?: string, returnTo = "/billing") =>
  request<{ authorization_url: string; state: string; expires_at: string }>("/oidc/start", {
    method: "POST",
    body: JSON.stringify({ tenant_id: tenantId || null, return_to: returnTo }),
  });

export const listExternalIdentities = () =>
  request<{ identities: ExternalIdentity[] }>("/identities").then((r) => r.identities);
export const bindIdentity = (input: { member_id: string; subject: string; email?: string }) =>
  request<ExternalIdentity>("/identities/bind", { method: "POST", body: JSON.stringify(input) });
export const unbindIdentity = (identityId: string) =>
  request<ExternalIdentity>(`/identities/${identityId}`, { method: "DELETE" });

export const listIssuers = () =>
  request<{ issuers: IssuerKey[] }>("/issuers").then((r) => r.issuers);
export const createIssuer = (input: Partial<IssuerKey>) =>
  request<IssuerKey>("/issuers", { method: "POST", body: JSON.stringify(input) });
export const updateIssuer = (issuerId: string, input: Partial<IssuerKey>) =>
  request<IssuerKey>(`/issuers/${issuerId}`, { method: "PATCH", body: JSON.stringify(input) });
export const revokeIssuer = (issuerId: string, cascade?: boolean) =>
  request<{ ok: boolean; revoked_keys: number }>(
    `/issuers/${issuerId}${cascade === undefined ? "" : `?cascade=${cascade}`}`,
    { method: "DELETE" }
  );

export const listShortKeys = (params?: { state?: string; source?: string; issuer_id?: string }) => {
  const query = new URLSearchParams();
  if (params?.state) query.set("state", params.state);
  if (params?.source) query.set("source", params.source);
  if (params?.issuer_id) query.set("issuer_id", params.issuer_id);
  const suffix = query.toString() ? `?${query.toString()}` : "";
  return request<{ keys: ShortKey[] }>(`/keys${suffix}`).then((r) => r.keys);
};
export const createShortKey = (input: Record<string, unknown>) =>
  request<ShortKey & { key: string }>("/keys", { method: "POST", body: JSON.stringify(input) });
export const rotateShortKey = (keyId: string, graceSeconds = 0) =>
  request<ShortKey & { key: string }>(`/keys/${keyId}/rotate`, {
    method: "POST",
    body: JSON.stringify({ grace_seconds: graceSeconds }),
  });
export const revokeShortKey = (keyId: string) =>
  request<{ ok: boolean }>(`/keys/${keyId}`, { method: "DELETE" });
export const bulkRevokeKeys = (input: Record<string, unknown>) =>
  request<{ revoked: number; ids: string[] }>("/keys/bulk-revoke", {
    method: "POST",
    body: JSON.stringify(input),
  });
export const listExpiringKeys = (withinSeconds = 3600) =>
  request<{ keys: ShortKey[] }>(`/keys/expiring?within_seconds=${withinSeconds}`).then((r) => r.keys);

export const queryIdentityAudit = (params?: Record<string, string>) => {
  const query = new URLSearchParams(params ?? {});
  const suffix = query.toString() ? `?${query.toString()}` : "";
  return request<{ audit: IdentityAuditEvent[]; total: number }>(`/audit${suffix}`);
};
export const identityAuditExportUrl = (format: "csv" | "json", params?: Record<string, string>) => {
  const query = new URLSearchParams({ format, ...(params ?? {}) });
  return `${API_URL}/api/identity/audit/export?${query.toString()}`;
};

export const getIdentityConfig = () => request<IdentityConfig>("/config");
export const saveIdentityConfig = (input: Partial<IdentityConfig>) =>
  request<IdentityConfig>("/config", { method: "PUT", body: JSON.stringify(input) });

export const exchangeToken = (input: Record<string, unknown>) =>
  request<{ key: string; id: string; expires_at: string; tenant_id: string }>("/token/exchange", {
    method: "POST",
    body: JSON.stringify(input),
  });
