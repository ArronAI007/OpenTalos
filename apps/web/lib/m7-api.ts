export const M7_API_URL = (
  process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8400"
).replace(/\/+$/, "");

export function m7Endpoint(path: string): string {
  return `${M7_API_URL}/api/m7${path.startsWith("/") ? path : `/${path}`}`;
}

export interface PrivacySettings {
  enabled: boolean;
  fail_closed: boolean;
  placeholder_ttl_seconds: number;
  never_mask: string[];
}

export interface PrivacyRule {
  id: string;
  title: string;
  pattern: string;
  action: "mask" | "warn" | "block";
  category: string;
  builtin: boolean;
  enabled: boolean;
}

export interface PrivacyAuditEntry {
  id: string;
  request_id: string | null;
  scope: string;
  rule_id: string;
  category: string;
  action: string;
  placeholder: string | null;
  created_at: string;
}

export interface SharingConfig {
  enabled: boolean;
  bind_host: string;
  port: number;
  tls_enabled: boolean;
  tls_cert: string;
  tls_key: string;
  mtls_enabled: boolean;
  mtls_ca: string;
}

async function fetchJson<T>(url: string, init?: RequestInit): Promise<T> {
  const res = await fetch(url, {
    ...init,
    headers: {
      "Content-Type": "application/json",
      ...(init?.headers ?? {}),
    },
  });
  if (!res.ok) throw new Error(`API ${res.status} ${res.statusText}`);
  return res.json() as Promise<T>;
}

export async function getPrivacySettings(): Promise<PrivacySettings> {
  return fetchJson(`${M7_API_URL}/api/m7/privacy/settings`, { cache: "no-store" });
}

export async function updatePrivacySettings(
  patch: Partial<PrivacySettings>,
): Promise<PrivacySettings> {
  return fetchJson(`${M7_API_URL}/api/m7/privacy/settings`, {
    method: "PATCH",
    body: JSON.stringify(patch),
  });
}

export async function listPrivacyRules(): Promise<PrivacyRule[]> {
  return fetchJson<{ rules: PrivacyRule[] }>(`${M7_API_URL}/api/m7/privacy/rules`, {
    cache: "no-store",
  }).then((data) => data.rules);
}

export async function savePrivacyRule(input: {
  id: string;
  pattern: string;
  action: "mask" | "warn" | "block";
  title: string;
  category?: string;
}): Promise<PrivacyRule> {
  return fetchJson(`${M7_API_URL}/api/m7/privacy/rules`, {
    method: "POST",
    body: JSON.stringify(input),
  });
}

export async function deletePrivacyRule(ruleId: string): Promise<void> {
  const res = await fetch(`${M7_API_URL}/api/m7/privacy/rules/${encodeURIComponent(ruleId)}`, {
    method: "DELETE",
  });
  if (!res.ok) throw new Error(`API ${res.status} ${res.statusText}`);
}

export async function testPrivacy(text: string): Promise<{ text: string; detections?: unknown[] }> {
  return fetchJson(`${M7_API_URL}/api/m7/privacy/test`, {
    method: "POST",
    body: JSON.stringify({ text }),
  });
}

export interface PrivacyMaskingRequest {
  id: string;
  request_id: string | null;
  scope: string;
  created_at: string;
  original_preview: string | null;
  masked_preview: string | null;
  detections: unknown[];
}

export async function listPrivacyRequests(limit = 30): Promise<PrivacyMaskingRequest[]> {
  return fetchJson<{ requests: PrivacyMaskingRequest[] }>(
    `${M7_API_URL}/api/m7/privacy/requests?limit=${encodeURIComponent(String(limit))}`,
    { cache: "no-store" },
  ).then((data) => data.requests);
}

export async function listPrivacyAudit(): Promise<PrivacyAuditEntry[]> {
  return fetchJson<{ audit: PrivacyAuditEntry[] }>(`${M7_API_URL}/api/m7/privacy/audit`, {
    cache: "no-store",
  }).then((data) => data.audit);
}

export async function getSharingConfig(): Promise<SharingConfig> {
  return fetchJson(`${M7_API_URL}/api/m7/sharing/config`, { cache: "no-store" });
}

export async function updateSharingConfig(patch: Partial<SharingConfig>): Promise<SharingConfig> {
  return fetchJson(`${M7_API_URL}/api/m7/sharing/config`, {
    method: "PUT",
    body: JSON.stringify(patch),
  });
}
