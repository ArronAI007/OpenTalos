import { API_URL } from "./api";
import { billingAuthHeaders } from "./billing-api";

export interface ModelRateLimit {
  model_pattern: string;
  rpm?: number | null;
  tpm?: number | null;
  max_concurrency?: number | null;
}

export interface Plan {
  id: string;
  code: string;
  name: string;
  description: string;
  status: "active" | "archived";
  is_default: boolean;
  allowed_models: string[];
  monthly_requests: number | null;
  monthly_tokens: number | null;
  monthly_cost_micros: number | null;
  rpm: number | null;
  tpm: number | null;
  max_concurrency: number | null;
  model_rate_limits: ModelRateLimit[];
  overage_mode: "block" | "wallet";
  created_at: string;
  updated_at: string;
  archived_at?: string | null;
  duplicate?: boolean;
}

export interface PlanPayload {
  code?: string;
  name?: string;
  description?: string;
  is_default?: boolean;
  allowed_models?: string[];
  monthly_requests?: number | null;
  monthly_tokens?: number | null;
  monthly_cost_micros?: number | null;
  rpm?: number | null;
  tpm?: number | null;
  max_concurrency?: number | null;
  model_rate_limits?: ModelRateLimit[];
  overage_mode?: "block" | "wallet";
}

export interface PlanAssignment {
  id: string;
  tenant_id?: string;
  plan_id: string;
  plan_code?: string;
  plan_name?: string;
  effective_from: string;
  effective_to: string | null;
  assigned_by_type?: string;
  assigned_by_member_id?: string | null;
  assigned_by_label?: string | null;
  reason?: string;
}

export interface TenantPlanResponse {
  tenant_id: string;
  plan: Plan | null;
  assignment: PlanAssignment | null;
  legacy?: boolean;
  duplicate?: boolean;
}

export interface PlanQuotaMetric {
  limit: number | null;
  used: number;
  remaining: number | null;
  percent: number | null;
  overage: number;
  overage_mode: "block" | "wallet" | null;
}

export interface PlanUsage {
  tenant_id: string;
  period_id: string;
  period_start: string;
  period_end: string;
  reset_at: string;
  plan: Plan | null;
  legacy: boolean;
  quotas: {
    requests: PlanQuotaMetric;
    tokens: PlanQuotaMetric;
    cost_micros: PlanQuotaMetric;
  };
  in_flight_requests: number;
  rate_limits: {
    rpm: { limit: number | null; used: number };
    tpm: { limit: number | null; used: number };
    max_concurrency: { limit: number | null; active: number };
  };
  model_rate_limits: ModelRateLimit[];
  allowed_models: string[];
}

export interface GovernanceDenial {
  id: string;
  request_id: string | null;
  tenant_id: string | null;
  key_id: string | null;
  model_requested: string | null;
  category: string;
  limit_type: string | null;
  http_status: number;
  retry_after: number | null;
  created_at: string;
}

export interface DenialSummary {
  tenant_id: string;
  denials: GovernanceDenial[];
  summary: Record<string, number>;
}

export interface GovernanceAuditEntry {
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

export interface GovernanceConfig {
  quota_alert_thresholds: number[];
  stale_lease_seconds: number;
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await fetch(`${API_URL}/api/governance${path}`, {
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
      // ignore parse errors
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

export const listPlans = (params?: { status?: string; limit?: number }) =>
  request<{ plans: Plan[] }>(`/plans${query(params ?? {})}`).then((result) => result.plans);

export const getPlan = (planId: string) => request<Plan>(`/plans/${encodeURIComponent(planId)}`);

export const createPlan = (payload: PlanPayload) =>
  request<Plan>("/plans", { method: "POST", body: JSON.stringify(payload) });

export const updatePlan = (planId: string, payload: PlanPayload) =>
  request<Plan>(`/plans/${encodeURIComponent(planId)}`, { method: "PATCH", body: JSON.stringify(payload) });

export const archivePlan = (planId: string) =>
  request<Plan>(`/plans/${encodeURIComponent(planId)}/archive`, { method: "POST" });

export const getTenantPlan = (tenantId: string) =>
  request<TenantPlanResponse>(`/tenants/${encodeURIComponent(tenantId)}/plan`);

export const assignTenantPlan = (tenantId: string, planId: string | null, reason = "") =>
  request<TenantPlanResponse>(`/tenants/${encodeURIComponent(tenantId)}/plan`, {
    method: "PUT",
    body: JSON.stringify({ plan_id: planId, reason }),
  });

export const getTenantPlanHistory = (tenantId: string, limit = 50) =>
  request<{ tenant_id: string; assignments: PlanAssignment[] }>(
    `/tenants/${encodeURIComponent(tenantId)}/plan/history?limit=${limit}`
  ).then((result) => result.assignments);

export const getTenantUsage = (tenantId: string, periodId?: string) =>
  request<PlanUsage>(`/tenants/${encodeURIComponent(tenantId)}/usage${query({ period_id: periodId })}`);

export const getTenantDenials = (
  tenantId: string,
  params?: { category?: string; from?: string; to?: string; limit?: number }
) => request<DenialSummary>(`/tenants/${encodeURIComponent(tenantId)}/denials${query(params ?? {})}`);

export const getGovernanceAudit = (params?: {
  tenant_id?: string;
  include_platform?: boolean;
  action?: string;
  limit?: number;
}) => request<{ audit: GovernanceAuditEntry[] }>(`/audit${query(params ?? {})}`).then((result) => result.audit);

export const getGovernanceConfig = () => request<GovernanceConfig>("/config");

export const saveGovernanceConfig = (input: Partial<GovernanceConfig>) =>
  request<GovernanceConfig>("/config", { method: "PUT", body: JSON.stringify(input) });
