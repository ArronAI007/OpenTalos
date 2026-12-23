import { API_URL } from "./api";
import { billingAuthHeaders } from "./billing-api";

export interface GuardrailRule {
  id: string;
  policy_id: string;
  tenant_id?: string | null;
  name: string;
  category: string;
  match_type: string;
  action: string;
  stage: string;
  patterns: string[];
  threshold: number | null;
  priority: number;
  enabled: boolean;
  display_label?: string | null;
}

export interface GuardrailPolicy {
  id: string;
  tenant_id?: string | null;
  is_template?: boolean;
  name: string;
  description: string;
  enabled: boolean;
  priority: number;
  stage: string;
  scope_models: string[];
  allowlist: string[];
  stream_buffer_chars: number;
  fail_mode: string;
  use_external_provider: boolean;
  rules: GuardrailRule[];
}

export interface GuardrailProviderConfig {
  tenant_id: string;
  enabled: boolean;
  provider_name: string | null;
  provider_type: string | null;
  endpoint: string | null;
  plugin_id: string | null;
  credential_set: boolean;
  timeout_seconds: number;
  confidence_threshold: number;
  send_raw_content: boolean;
  outbound_ack: boolean;
  raw_ack_by_member_id?: string | null;
  raw_ack_at?: string | null;
  health_status: string;
  last_error: string | null;
  last_checked_at: string | null;
}

export interface GuardrailEvent {
  id: string;
  request_id: string | null;
  tenant_id: string | null;
  key_id: string | null;
  model: string | null;
  policy_id: string | null;
  rule_id: string | null;
  category: string | null;
  action: string;
  stage: string;
  source: string;
  result: string;
  provider_name: string | null;
  provider_latency_ms: number | null;
  match_count: number;
  error_code: string | null;
  http_status: number | null;
  created_at: string;
}

export interface GuardrailEventsResponse {
  tenant_id: string;
  events: GuardrailEvent[];
  total: number;
  summary: {
    by_category: Record<string, number>;
    by_action: Record<string, number>;
    by_stage: Record<string, number>;
    by_result: Record<string, number>;
  };
}

export interface GuardrailTestResponse {
  decision: string;
  provider_used: boolean;
  provider_error: string | null;
  hits: Array<Record<string, unknown>>;
  warnings: Array<Record<string, unknown>>;
  redacted_preview: string;
}

export interface GuardrailPlatformConfig {
  external_provider_allowed: boolean;
  max_policies_per_tenant: number;
  max_rules_per_policy: number;
  max_scan_chars: number;
  stream_buffer_default_chars: number;
  stream_buffer_max_chars: number;
  external_timeout_max_seconds: number;
  external_response_max_bytes: number;
  event_retention_days: number;
  auto_apply_platform_template: boolean;
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await fetch(`${API_URL}/api/guardrails${path}`, {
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
      // ignore parse failures
    }
    throw new Error(message);
  }
  return (await response.json()) as T;
}

function query(params: Record<string, string | number | boolean | undefined>): string {
  const search = new URLSearchParams();
  for (const [key, value] of Object.entries(params)) {
    if (value !== undefined && value !== null && value !== "") search.set(key, String(value));
  }
  const text = search.toString();
  return text ? `?${text}` : "";
}

export const listPolicies = (tenantId?: string) =>
  request<{ tenant_id: string; policies: GuardrailPolicy[] }>(`/policies${query({ tenant_id: tenantId })}`).then(
    (result) => result.policies
  );
export const createPolicy = (input: Record<string, unknown>, tenantId?: string) =>
  request<GuardrailPolicy>(`/policies${query({ tenant_id: tenantId })}`, {
    method: "POST", body: JSON.stringify(input),
  });
export const updatePolicy = (policyId: string, input: Record<string, unknown>, tenantId?: string) =>
  request<GuardrailPolicy>(`/policies/${encodeURIComponent(policyId)}${query({ tenant_id: tenantId })}`, {
    method: "PATCH", body: JSON.stringify(input),
  });
export const deletePolicy = (policyId: string, tenantId?: string) =>
  request<{ ok: boolean }>(`/policies/${encodeURIComponent(policyId)}${query({ tenant_id: tenantId })}`, {
    method: "DELETE",
  });
export const createRule = (policyId: string, input: Record<string, unknown>, tenantId?: string) =>
  request<GuardrailRule>(`/policies/${encodeURIComponent(policyId)}/rules${query({ tenant_id: tenantId })}`, {
    method: "POST", body: JSON.stringify(input),
  });
export const updateRule = (ruleId: string, input: Record<string, unknown>) =>
  request<GuardrailRule>(`/rules/${encodeURIComponent(ruleId)}`, { method: "PATCH", body: JSON.stringify(input) });
export const deleteRule = (ruleId: string) =>
  request<{ ok: boolean }>(`/rules/${encodeURIComponent(ruleId)}`, { method: "DELETE" });

export const getTemplate = () =>
  request<{ template: GuardrailPolicy | null }>("/template").then((result) => result.template);
export const saveTemplate = (input: Record<string, unknown>) =>
  request<{ template: GuardrailPolicy }>("/template", { method: "PUT", body: JSON.stringify(input) }).then(
    (result) => result.template
  );
export const deleteTemplate = () => request<{ ok: boolean }>("/template", { method: "DELETE" });
export const applyTemplate = (tenantId: string, enabled = false) =>
  request<GuardrailPolicy>(`/tenants/${encodeURIComponent(tenantId)}/apply-template`, {
    method: "POST", body: JSON.stringify({ enabled }),
  });

export const getProvider = (tenantId?: string) =>
  request<GuardrailProviderConfig>(`/provider${query({ tenant_id: tenantId })}`);
export const saveProvider = (input: Record<string, unknown>, tenantId?: string) =>
  request<GuardrailProviderConfig>(`/provider${query({ tenant_id: tenantId })}`, {
    method: "PUT", body: JSON.stringify(input),
  });
export const deleteProvider = (tenantId?: string) =>
  request<{ ok: boolean }>(`/provider${query({ tenant_id: tenantId })}`, { method: "DELETE" });

export const testGuardrail = (input: {
  text: string;
  stage?: string;
  model?: string | null;
  use_provider?: boolean;
}, tenantId?: string) =>
  request<GuardrailTestResponse>(`/test${query({ tenant_id: tenantId })}`, {
    method: "POST", body: JSON.stringify(input),
  });

export const listGuardrailEvents = (params?: {
  tenant_id?: string;
  category?: string;
  action?: string;
  stage?: string;
  model?: string;
  from?: string;
  to?: string;
  limit?: number;
}) => request<GuardrailEventsResponse>(`/events${query(params ?? {})}`);

export const guardrailEventsExportUrl = (
  format: "csv" | "json",
  params?: Record<string, string | undefined>
) => `${API_URL}/api/guardrails/events/export${query({ format, ...(params ?? {}) })}`;

export const getGuardrailConfig = () => request<GuardrailPlatformConfig>("/config");
export const saveGuardrailConfig = (input: Partial<GuardrailPlatformConfig>) =>
  request<GuardrailPlatformConfig>("/config", { method: "PUT", body: JSON.stringify(input) });
