import { API_URL } from "./api";

export interface BillingPrincipal {
  member: { id: string; username: string; display_name: string; role: string; status: string };
  tenant: { id: string; name: string; currency: string; status: string; is_default?: number };
  role: string;
  permissions: string[];
  local: boolean;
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
  details: { rows: Array<Record<string, unknown>> };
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

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await fetch(`${API_URL}/api/billing${path}`, {
    ...init,
    headers: { "Content-Type": "application/json", ...(init?.headers ?? {}) },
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

export const login = (username: string, password: string) =>
  request<{ token: string; member: BillingPrincipal["member"]; tenant: BillingPrincipal["tenant"] }>(
    "/auth/login",
    { method: "POST", body: JSON.stringify({ username, password }) }
  );
export const logout = () => request<{ ok: boolean }>("/auth/logout", { method: "POST" });
export const getPrincipal = () => request<BillingPrincipal>("/auth/me");
export const listMembers = () => request<{ members: BillingPrincipal["member"][] }>("/members");
export const createMember = (input: { username: string; password: string; role: string; display_name?: string }) =>
  request<BillingPrincipal["member"]>("/members", { method: "POST", body: JSON.stringify(input) });
export const getWallet = () => request<Wallet>("/wallet");
export const getLedger = () => request<{ entries: LedgerEntry[] }>("/ledger?limit=50");
export const adjustWallet = (input: { amount_micros: number; direction: "credit" | "debit"; reason: string }) =>
  request<{ ok: boolean }>("/wallet/adjust", { method: "POST", body: JSON.stringify(input) });
export const verifyWallet = () => request<{ ok: boolean }>("/wallet/verify", { method: "POST" });
export const listPrices = () => request<{ prices: SalePrice[] }>("/prices");
export const savePrice = (modelId: string, input: Partial<SalePrice>) =>
  request<SalePrice>(`/prices/${encodeURIComponent(modelId)}`, {
    method: "PUT",
    body: JSON.stringify(input),
  });
export const listAllowances = () =>
  request<{ allowances: Allowance[]; rules: Array<Record<string, unknown>> }>("/allowances");
export const grantAllowance = (input: { kind: "amount"; total_micros: number; note?: string }) =>
  request<Allowance>("/allowances", { method: "POST", body: JSON.stringify(input) });
export const listStatements = () => request<{ statements: Statement[] }>("/statements");
export const closePeriod = (periodId: string) =>
  request<{ ok: boolean }>("/periods/close", { method: "POST", body: JSON.stringify({ period_id: periodId }) });
export const exportStatementUrl = (statementId: string, format: "csv" | "markdown" = "csv") =>
  `${API_URL}/api/billing/statements/${statementId}/export?format=${format}`;
export const listInvoices = () => request<{ invoices: InvoiceRequest[] }>("/invoices");
export const createInvoice = (input: { statement_id: string; amount_micros: number; note?: string }) =>
  request<InvoiceRequest>("/invoices", { method: "POST", body: JSON.stringify(input) });
export const listOrders = () => request<{ orders: PaymentOrder[] }>("/orders");
export const createOrder = (input: { amount_micros: number; method?: string; note?: string }) =>
  request<PaymentOrder>("/orders", { method: "POST", body: JSON.stringify(input) });
export const confirmOrder = (orderId: string, input: { external_txn_id: string; amount_micros: number }) =>
  request<{ ok: boolean }>(`/orders/${orderId}/confirm`, { method: "POST", body: JSON.stringify(input) });
export const refundOrder = (orderId: string, input: { amount_micros: number; reason: string }) =>
  request<{ ok: boolean }>(`/orders/${orderId}/refund`, { method: "POST", body: JSON.stringify(input) });
export const getBudget = () =>
  request<{ rule: BudgetRule; period_id: string; period_spend_micros: number }>("/budget");
export const saveBudget = (input: Partial<BudgetRule>) =>
  request<BudgetRule>("/budget", { method: "PUT", body: JSON.stringify(input) });
export const listAlerts = () => request<{ alerts: AlertEvent[] }>("/alerts?limit=50");
export const formatMicros = (micros: number, currency = "USD") =>
  `${currency} ${(micros / 1_000_000).toFixed(4)}`;
export const toMicros = (major: number) => Math.round(major * 1_000_000);
