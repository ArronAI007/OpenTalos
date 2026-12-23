import { API_URL } from "./api";

let memoryToken: string | null = null;

const TOKEN_KEY = "opentalos.billing.token";

function readStoredToken(): string | null {
  if (memoryToken) return memoryToken;
  if (typeof window !== "undefined") {
    try {
      memoryToken = window.sessionStorage.getItem(TOKEN_KEY);
    } catch {
      memoryToken = null;
    }
  }
  return memoryToken;
}

export function getBillingToken(): string | null {
  return readStoredToken();
}

export function setBillingToken(token: string | null): void {
  memoryToken = token;
  if (typeof window !== "undefined") {
    try {
      if (token) window.sessionStorage.setItem(TOKEN_KEY, token);
      else window.sessionStorage.removeItem(TOKEN_KEY);
    } catch {
      // storage may be unavailable; memory token still works in this tab
    }
  }
}

export function clearBillingToken(): void {
  setBillingToken(null);
}

export function billingAuthHeaders(): Record<string, string> {
  const token = readStoredToken();
  return token ? { Authorization: `Bearer ${token}` } : {};
}

export interface BillingPrincipal {
  member: { id: string; username: string; display_name: string; role: string; status: string };
  tenant: { id: string; name: string; currency: string; status: string; is_default?: number };
  role: string;
  permissions: string[];
  local: boolean;
  platform_admin?: boolean;
}

export interface Tenant {
  id: string;
  name: string;
  status: string;
  currency: string;
  timezone?: string;
  is_default?: number;
}

export interface Wallet {
  tenant_id: string;
  currency: string;
  balance_micros: number;
  frozen_micros: number;
  available_micros: number;
  debt_micros: number;
  lifetime_spent_micros: number;
}

export interface LedgerEntry {
  id: string;
  entry_type: string;
  amount_micros: number;
  currency: string;
  ref_type: string | null;
  ref_id: string | null;
  note: string | null;
  created_at: string;
}

export interface SalePrice {
  id: string;
  model_id: string;
  input_per_mtok_micros: number;
  output_per_mtok_micros: number;
  cached_per_mtok_micros: number;
  reasoning_per_mtok_micros: number;
  markup_basis_points: number | null;
  explicit_free: boolean;
  effective_from: string;
}

export interface Allowance {
  id: string;
  kind: "amount" | "tokens";
  scope_model: string | null;
  total_micros: number;
  total_tokens: number;
  used_micros: number;
  used_tokens: number;
  source?: string;
  status: string;
  expires_at: string | null;
}

export interface Statement {
  id: string;
  tenant_id: string;
  period_id: string;
  currency: string;
  charge_total_micros: number;
  refund_total_micros: number;
  adjust_total_micros: number;
  billable_micros: number;
  differences: Array<Record<string, unknown>>;
  details: {
    rows: Array<Record<string, unknown>>;
    by_model?: Array<{
      model: string;
      requests?: number;
      input_tokens?: number;
      output_tokens?: number;
      charge_micros: number;
    }>;
    late_settlements?: Array<Record<string, unknown>>;
    notes?: string[];
  };
  internal?: {
    cost_total_micros: number;
    margin_total_micros: number;
    charges: number;
  };
}

export interface InvoiceRequest {
  id: string;
  statement_id: string;
  amount_micros: number;
  status: string;
  note: string | null;
  created_at: string;
}

export interface PaymentOrder {
  id: string;
  amount_micros: number;
  currency: string;
  method: string;
  status: string;
  expires_at: string | null;
  external_txn_id: string | null;
}

export interface BudgetRule {
  tenant_id: string;
  monthly_soft_micros: number | null;
  hard_limit_micros: number | null;
  low_balance_micros: number | null;
  channels: string[];
  webhook_url: string | null;
  enabled: boolean;
}

export interface AlertEvent {
  id: string;
  rule_kind: string;
  threshold_micros: number | null;
  current_micros: number | null;
  channel: string;
  status: string;
  created_at: string;
}

export interface BillingConfig {
  default_markup_basis_points: number;
  billing_timezone: string;
  estimate_safety_basis_points: number;
  session_ttl_seconds: number;
  order_ttl_seconds: number;
  free_grant_rules: Array<Record<string, unknown>>;
}

export interface AuditEntry {
  id: string;
  tenant_id: string | null;
  actor_member_id: string | null;
  action: string;
  details: string;
  created_at: string;
}

export interface ReconciliationResult {
  ok: boolean;
  id: string;
  channel: string;
  channel_summary: { count: number; total_micros: number };
  platform_summary: { count: number; total_micros: number };
  differences: Array<Record<string, unknown>>;
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await fetch(`${API_URL}/api/billing${path}`, {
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
      // keep status message
    }
    throw new Error(message);
  }
  return (await response.json()) as T;
}

export const login = async (username: string, password: string) => {
  const result = await request<{
    token: string;
    member: BillingPrincipal["member"];
    tenant: BillingPrincipal["tenant"];
  }>("/auth/login", { method: "POST", body: JSON.stringify({ username, password }) });
  setBillingToken(result.token);
  return result;
};
export const logout = async () => {
  try {
    return await request<{ ok: boolean }>("/auth/logout", { method: "POST" });
  } finally {
    clearBillingToken();
  }
};
export const getPrincipal = () => request<BillingPrincipal>("/auth/me");
export const listAudit = (limit = 100) => request<{ audit: AuditEntry[] }>(`/audit?limit=${limit}`);

export const listTenants = () => request<{ tenants: Tenant[] }>("/tenants");
export const createTenant = (input: {
  name: string;
  currency?: string;
  owner_username?: string;
  owner_password?: string;
}) => request<Tenant>("/tenants", { method: "POST", body: JSON.stringify(input) });

export const listMembers = () => request<{ members: BillingPrincipal["member"][] }>("/members");
export const createMember = (input: { username: string; password: string; role: string; display_name?: string }) =>
  request<BillingPrincipal["member"]>("/members", { method: "POST", body: JSON.stringify(input) });
export const updateMember = (
  memberId: string,
  input: { role?: string; status?: string; password?: string; display_name?: string }
) => request<BillingPrincipal["member"]>(`/members/${memberId}`, { method: "PATCH", body: JSON.stringify(input) });
export const deleteMember = (memberId: string) =>
  request<{ ok: boolean }>(`/members/${memberId}`, { method: "DELETE" });

export const getWallet = () => request<Wallet>("/wallet");
export const getLedger = () => request<{ entries: LedgerEntry[] }>("/ledger?limit=50");
export const adjustWallet = (input: { amount_micros: number; direction: "credit" | "debit"; reason: string }) =>
  request<{ ok: boolean }>("/wallet/adjust", { method: "POST", body: JSON.stringify(input) });
export const verifyWallet = () => request<{ ok: boolean }>("/wallet/verify", { method: "POST" });

export const listPrices = () => request<{ prices: SalePrice[] }>("/prices");
export const resolvePrice = (modelId: string) =>
  request<{ priced: boolean; source: string; prices: Record<string, number> }>(
    `/prices/resolved/${encodeURIComponent(modelId)}`
  );
export const savePrice = (modelId: string, input: Partial<SalePrice>) =>
  request<SalePrice>(`/prices/${encodeURIComponent(modelId)}`, {
    method: "PUT",
    body: JSON.stringify(input),
  });
export const listAllowances = () =>
  request<{ allowances: Allowance[]; rules: Array<Record<string, unknown>> }>("/allowances");
export const grantAllowance = (input: {
  kind: "amount" | "tokens";
  total_micros?: number;
  total_tokens?: number;
  note?: string;
}) => request<Allowance>("/allowances", { method: "POST", body: JSON.stringify(input) });
export const revokeAllowance = (grantId: string) =>
  request<Allowance>(`/allowances/${grantId}`, { method: "DELETE" });
export const saveAllowanceRules = (rules: Array<Record<string, unknown>>) =>
  request<{ rules: Array<Record<string, unknown>> }>("/allowances/rules", {
    method: "PUT",
    body: JSON.stringify({ rules }),
  });

export const listStatements = () => request<{ statements: Statement[] }>("/statements");
export const closePeriod = (periodId: string) =>
  request<{ ok: boolean }>("/periods/close", { method: "POST", body: JSON.stringify({ period_id: periodId }) });
export const exportStatementUrl = (statementId: string, format: "csv" | "markdown" = "csv") =>
  `${API_URL}/api/billing/statements/${statementId}/export?format=${format}`;
export const listInvoices = () => request<{ invoices: InvoiceRequest[] }>("/invoices");
export const createInvoice = (input: { statement_id: string; amount_micros: number; note?: string }) =>
  request<InvoiceRequest>("/invoices", { method: "POST", body: JSON.stringify(input) });
export const updateInvoice = (
  invoiceId: string,
  input: { status: "issued" | "void"; note?: string; void_reason?: string }
) => request<InvoiceRequest>(`/invoices/${invoiceId}`, { method: "PATCH", body: JSON.stringify(input) });

export const listOrders = () => request<{ orders: PaymentOrder[] }>("/orders");
export const createOrder = (input: { amount_micros: number; method?: string; note?: string }) =>
  request<PaymentOrder>("/orders", { method: "POST", body: JSON.stringify(input) });
export const confirmOrder = (orderId: string, input: { external_txn_id: string; amount_micros: number }) =>
  request<{ ok: boolean }>(`/orders/${orderId}/confirm`, { method: "POST", body: JSON.stringify(input) });
export const refundOrder = (orderId: string, input: { amount_micros: number; reason: string }) =>
  request<{ ok: boolean }>(`/orders/${orderId}/refund`, { method: "POST", body: JSON.stringify(input) });
export const listRefunds = (orderId?: string) =>
  request<{ refunds: Array<Record<string, unknown>> }>(orderId ? `/refunds?order_id=${orderId}` : "/refunds");
export const exportReconciliationUrl = (periodStart: string, periodEnd: string) =>
  `${API_URL}/api/billing/reconciliation/export?period_start=${encodeURIComponent(periodStart)}&period_end=${encodeURIComponent(periodEnd)}`;
export const reconcile = (input: {
  channel: string;
  rows: Array<{ transaction_id: string; amount_micros: number }>;
  period_start: string;
  period_end: string;
}) => request<ReconciliationResult>("/reconciliation", { method: "POST", body: JSON.stringify(input) });

export const getBudget = () =>
  request<{ rule: BudgetRule; period_id: string; period_spend_micros: number }>("/budget");
export const saveBudget = (input: Partial<BudgetRule>) =>
  request<BudgetRule>("/budget", { method: "PUT", body: JSON.stringify(input) });
export const listAlerts = () => request<{ alerts: AlertEvent[] }>("/alerts?limit=50");
export const getConfig = () => request<BillingConfig>("/config");
export const saveConfig = (input: Partial<BillingConfig>) =>
  request<BillingConfig>("/config", { method: "PUT", body: JSON.stringify(input) });

export const formatMicros = (micros: number, currency = "USD") =>
  `${currency} ${(micros / 1_000_000).toFixed(4)}`;
export const toMicros = (major: number) => Math.round(major * 1_000_000);
export const fromMicros = (micros: number) => micros / 1_000_000;
