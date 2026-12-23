import { API_URL } from "./api";
import type { GatewayRequest } from "./gateway-api";

declare global {
  interface Window {
    pywebview?: {
      api?: {
        save_usage_csv?: (
          url: string,
          filename?: string
        ) => Promise<{ saved?: string | null; cancelled?: boolean; error?: string }>;
        save_text_file?: (
          content: string,
          filename?: string
        ) => Promise<{ saved?: string | null; cancelled?: boolean; error?: string }>;
      };
    };
  }
}

export interface ProviderPreset {
  id: string;
  label: string;
  backend: "openai-compatible" | "openai-responses" | "anthropic" | "gemini" | "mock";
  default_base_url: string | null;
  api_key_label: string;
  supports_model_discovery: boolean;
  category: "provider" | "relay" | "local" | "custom";
}

export interface ProviderAccount {
  id: string;
  created_at: string;
  updated_at: string;
  provider: string;
  name: string;
  backend: "openai-compatible" | "openai-responses" | "anthropic" | "gemini" | "mock";
  base_url: string | null;
  api_key_masked: string;
  proxy_url: string | null;
  enabled: boolean;
  model_count: number;
}

export interface AccountHealth {
  provider: string;
  account_name: string;
  last_used_at: string;
  requests: number;
  total_tokens: number;
  cost_usd: number;
  days: Array<{
    day: string;
    total_tokens: number;
    cost_usd: number;
  }>;
}

export interface ModelDescriptor {
  id: string;
  account_id: string;
  provider: string;
  account_name: string;
  model_id: string;
  display_name: string;
  protocol: string;
  purpose?: "chat" | "embedding";
  context_window: number | null;
  supports_tools: boolean;
  supports_thinking: boolean;
  supports_vision?: boolean;
  source: string;
  fetched_at: string;
}

export interface DefaultModel {
  account_id: string;
  provider: string;
  account_name: string;
  backend: string;
  base_url: string | null;
  proxy_url: string | null;
  model_id: string;
  display_name: string;
  protocol: string;
  purpose?: "chat" | "embedding";
  selection: "manual" | "automatic";
}

export interface DefaultModels {
  chat: DefaultModel | null;
  embedding: DefaultModel | null;
}

export interface ControlPlaneProfile {
  id: string;
  name: string;
  payload: Record<string, unknown>;
  created_at: string;
  updated_at: string;
}

export type RoutingMode = "order" | "rotate" | "usage" | "smart" | "pace" | "weight";
export type RoutingPreference = "none" | "free" | "cheapest" | "fastest";

export interface RoutingGroupMember {
  target: string;
  position: number;
  weight: number;
}

export interface RoutingGroup {
  id: string;
  name: string;
  mode: RoutingMode;
  sticky: boolean;
  preference?: RoutingPreference;
  purpose?: "chat" | "embedding";
  intent_model: string | null;
  created_at: string;
  updated_at: string;
  members: RoutingGroupMember[];
  intents: Array<{ id: string; name: string; keywords: string; target: string; position: number }>;
}

export interface QuotaSnapshot {
  id: string;
  account_id: string;
  window_name: string;
  remaining: number;
  limit_value: number;
  unit: string;
  reset_at: string | null;
  read_at: string;
}

export interface ModelPrice {
  model_id: string;
  input_per_mtok: number;
  output_per_mtok: number;
  cached_per_mtok: number | null;
  reasoning_per_mtok: number | null;
  updated_at: string;
}

export interface ModelPriceList {
  prices: ModelPrice[];
  currency: string;
}

export interface UsageBucket {
  input_tokens: number;
  output_tokens: number;
  cached_tokens: number;
  reasoning_tokens: number;
  total_tokens: number;
  cost_usd: number;
  requests: number;
}

export interface UsageSummary extends UsageBucket {
  currency: string;
  accounts: Array<UsageBucket & { provider: string; account_name: string }>;
  providers: Array<UsageBucket & { provider: string }>;
  clients: Array<UsageBucket & { client_name: string }>;
  contexts: Array<{
    model_resolved: string;
    provider: string | null;
    account_name: string | null;
    requests: number;
    avg_input_tokens: number;
    max_input_tokens: number;
    context_window: number;
  }>;
}

export interface CreateProviderAccountInput {
  provider: string;
  name: string;
  backend: ProviderPreset["backend"];
  base_url?: string;
  api_key: string;
  proxy_url?: string;
}

export interface UpdateProviderAccountInput {
  name?: string;
  base_url?: string;
  api_key?: string;
  proxy_url?: string;
  enabled?: boolean;
}

export function modelControlPresetDefaults(preset: ProviderPreset): {
  backend: ProviderPreset["backend"];
  baseUrl: string;
} {
  return {
    backend: preset.backend,
    baseUrl: preset.default_base_url ?? "",
  };
}

export function modelControlModelsUrl(
  apiUrl: string,
  accountId?: string,
  query?: string
): string {
  const params = new URLSearchParams();
  if (accountId) params.set("account_id", accountId);
  if (query) params.set("q", query);
  const suffix = params.size ? `?${params.toString()}` : "";
  return `${apiUrl.replace(/\/$/, "")}/api/model-control/models${suffix}`;
}

export function parseRoutingTargets(text: string): Array<{ target: string; weight: number }> {
  return text
    .split(/[\n,]/)
    .map((target) => target.trim())
    .filter(Boolean)
    .map((target) => ({ target, weight: 1 }));
}

export function parseWeightedRoutingTargets(
  text: string
): Array<{ target: string; weight: number }> {
  return text
    .split(/[\n,]/)
    .map((line) => line.trim())
    .filter(Boolean)
    .map((line) => {
      const match = line.match(/^(.*?)(?:\s*[|@]\s*(\d+(?:\.\d+)?))?$/);
      return {
        target: (match?.[1] ?? line).trim(),
        weight: Number(match?.[2] ?? 1),
      };
    })
    .filter((item) => item.target && item.weight > 0);
}

async function fetchJson<T>(url: string, init?: RequestInit): Promise<T> {
  const response = await fetch(url, init);
  if (!response.ok) {
    const data = await response.json().catch(() => null);
    const detail = data && typeof data.detail === "string" ? data.detail : null;
    throw new Error(detail ?? `API ${response.status} ${response.statusText}`);
  }
  return response.json() as Promise<T>;
}

export async function listModelControlPresets(): Promise<ProviderPreset[]> {
  return fetchJson<{ presets: ProviderPreset[] }>(
    `${API_URL}/api/model-control/presets`,
    { cache: "no-store" }
  ).then((data) => data.presets);
}

export async function listAccountHealth(): Promise<AccountHealth[]> {
  return fetchJson<{ accounts: AccountHealth[] }>(
    `${API_URL}/api/model-control/accounts/health`,
    { cache: "no-store" }
  ).then((data) => data.accounts);
}

export async function listProviderAccounts(): Promise<ProviderAccount[]> {
  return fetchJson<{ accounts: ProviderAccount[] }>(
    `${API_URL}/api/model-control/accounts`,
    { cache: "no-store" }
  ).then((data) => data.accounts);
}

export async function createProviderAccount(
  input: CreateProviderAccountInput
): Promise<ProviderAccount> {
  return fetchJson<ProviderAccount>(`${API_URL}/api/model-control/accounts`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(input),
  });
}

export async function updateProviderAccount(
  accountId: string,
  input: UpdateProviderAccountInput
): Promise<ProviderAccount> {
  return fetchJson<ProviderAccount>(
    `${API_URL}/api/model-control/accounts/${accountId}`,
    {
      method: "PATCH",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(input),
    }
  );
}

export async function deleteProviderAccount(accountId: string): Promise<void> {
  const response = await fetch(
    `${API_URL}/api/model-control/accounts/${accountId}`,
    { method: "DELETE" }
  );
  if (!response.ok) throw new Error(`API ${response.status} ${response.statusText}`);
}

export async function discoverProviderModels(
  accountId: string
): Promise<ModelDescriptor[]> {
  return fetchJson<{ models: ModelDescriptor[] }>(
    `${API_URL}/api/model-control/accounts/${accountId}/discover`,
    { method: "POST" }
  ).then((data) => data.models);
}

export async function listControlPlaneModels(
  accountId?: string,
  query?: string
): Promise<ModelDescriptor[]> {
  return fetchJson<{ models: ModelDescriptor[] }>(
    modelControlModelsUrl(API_URL, accountId, query),
    { cache: "no-store" }
  ).then((data) => data.models);
}

export async function addControlPlaneModel(
  accountId: string,
  input: {
    model_id: string;
    display_name?: string;
    purpose: "chat" | "embedding";
  }
): Promise<ModelDescriptor> {
  return fetchJson<ModelDescriptor>(
    `${API_URL}/api/model-control/accounts/${accountId}/models`,
    {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(input),
    }
  );
}

export async function updateControlPlaneModel(
  modelRowId: string,
  input: { purpose?: "chat" | "embedding"; display_name?: string }
): Promise<ModelDescriptor> {
  return fetchJson<ModelDescriptor>(
    `${API_URL}/api/model-control/models/${modelRowId}`,
    {
      method: "PATCH",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(input),
    }
  );
}

export async function getEmbeddingConfig(): Promise<EmbeddingConfig> {
  return fetchJson<EmbeddingConfig>(
    `${API_URL}/api/model-control/embedding-config`,
    { cache: "no-store" }
  );
}

export async function saveEmbeddingConfig(
  input: Partial<EmbeddingConfig>
): Promise<EmbeddingConfig> {
  return fetchJson<EmbeddingConfig>(
    `${API_URL}/api/model-control/embedding-config`,
    {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(input),
    }
  );
}

export async function listDefaultModels(): Promise<DefaultModels> {
  return fetchJson<{ defaults: DefaultModels }>(
    `${API_URL}/api/model-control/default-models`,
    { cache: "no-store" }
  ).then((data) => data.defaults);
}

export async function setDefaultModel(
  purpose: "chat" | "embedding",
  accountId: string,
  modelId: string
): Promise<DefaultModels> {
  return fetchJson<{ defaults: DefaultModels }>(
    `${API_URL}/api/model-control/default-models/${purpose}`,
    {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ account_id: accountId, model_id: modelId }),
    }
  ).then((data) => data.defaults);
}

export async function clearDefaultModel(
  purpose: "chat" | "embedding"
): Promise<DefaultModels> {
  return fetchJson<{ defaults: DefaultModels }>(
    `${API_URL}/api/model-control/default-models/${purpose}`,
    { method: "DELETE" }
  ).then((data) => data.defaults);
}

export async function importLegacyProviderConfigs(): Promise<number> {
  return fetchJson<{ imported: number }>(
    `${API_URL}/api/model-control/imports/legacy`,
    { method: "POST" }
  ).then((data) => data.imported);
}

export async function listControlPlaneProfiles(): Promise<ControlPlaneProfile[]> {
  return fetchJson<{ profiles: ControlPlaneProfile[] }>(
    `${API_URL}/api/model-control/profiles`,
    { cache: "no-store" }
  ).then((data) => data.profiles);
}

export async function saveControlPlaneProfile(
  name: string,
  payload: Record<string, unknown>
): Promise<ControlPlaneProfile> {
  return fetchJson<ControlPlaneProfile>(`${API_URL}/api/model-control/profiles`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ name, payload }),
  });
}

export async function deleteControlPlaneProfile(profileId: string): Promise<void> {
  const response = await fetch(`${API_URL}/api/model-control/profiles/${profileId}`, {
    method: "DELETE",
  });
  if (!response.ok) throw new Error(`API ${response.status} ${response.statusText}`);
}

export async function listRoutingGroups(): Promise<RoutingGroup[]> {
  return fetchJson<{ groups: RoutingGroup[] }>(
    `${API_URL}/api/model-control/routing-groups`,
    { cache: "no-store" }
  ).then((data) => data.groups);
}

export interface EmbeddingConfig {
  max_inputs: number;
  max_chars_per_input: number;
  max_total_chars: number;
}

export async function createRoutingGroup(input: {
  name: string;
  mode: RoutingMode;
  members: Array<{ target: string; weight: number }>;
  sticky: boolean;
  preference?: RoutingPreference;
  purpose?: "chat" | "embedding";
}): Promise<RoutingGroup> {
  return fetchJson<RoutingGroup>(`${API_URL}/api/model-control/routing-groups`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(input),
  });
}

export async function updateRoutingGroup(
  groupId: string,
  input: {
    mode?: RoutingMode;
    members?: Array<{ target: string; weight: number }>;
    sticky?: boolean;
    intent_model?: string | null;
    preference?: RoutingPreference;
    purpose?: "chat" | "embedding";
  }
): Promise<RoutingGroup> {
  return fetchJson<RoutingGroup>(
    `${API_URL}/api/model-control/routing-groups/${groupId}`,
    {
      method: "PATCH",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(input),
    }
  );
}

export async function deleteRoutingGroup(groupId: string): Promise<void> {
  const response = await fetch(
    `${API_URL}/api/model-control/routing-groups/${groupId}`,
    { method: "DELETE" }
  );
  if (!response.ok) throw new Error(`API ${response.status} ${response.statusText}`);
}

export async function listQuotaSnapshots(accountId?: string): Promise<QuotaSnapshot[]> {
  const suffix = accountId ? `?account_id=${encodeURIComponent(accountId)}` : "";
  return fetchJson<{ quotas: QuotaSnapshot[] }>(
    `${API_URL}/api/model-control/quotas${suffix}`,
    { cache: "no-store" }
  ).then((data) => data.quotas);
}

export async function listQuotaHistory(options?: {
  accountId?: string;
  windowName?: string;
  limit?: number;
}): Promise<QuotaSnapshot[]> {
  const params = new URLSearchParams();
  if (options?.accountId) params.set("account_id", options.accountId);
  if (options?.windowName) params.set("window_name", options.windowName);
  if (options?.limit) params.set("limit", String(options.limit));
  const suffix = params.size ? `?${params.toString()}` : "";
  return fetchJson<{ quotas: QuotaSnapshot[] }>(
    `${API_URL}/api/model-control/quotas/history${suffix}`,
    { cache: "no-store" }
  ).then((data) => data.quotas);
}

export async function refreshProviderQuotas(accountId?: string): Promise<{
  results: Array<{
    account_id: string;
    account_name: string;
    provider: string;
    readings: number;
    error: string | null;
  }>;
}> {
  return fetchJson(`${API_URL}/api/model-control/quotas/refresh`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(accountId ? { account_id: accountId } : {}),
  });
}

export async function recordQuotaSnapshot(input: {
  account_id: string;
  window_name: string;
  remaining: number;
  limit_value: number;
  unit: string;
  reset_at?: string;
}): Promise<QuotaSnapshot> {
  return fetchJson<QuotaSnapshot>(`${API_URL}/api/model-control/quotas`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(input),
  });
}

export async function listModelPrices(): Promise<ModelPriceList> {
  return fetchJson<ModelPriceList>(`${API_URL}/api/model-control/prices`, {
    cache: "no-store",
  });
}

export async function saveModelPrice(input: {
  model_id: string;
  input_per_mtok: number;
  output_per_mtok: number;
  cached_per_mtok?: number | null;
  reasoning_per_mtok?: number | null;
}): Promise<ModelPrice> {
  return fetchJson<ModelPrice>(`${API_URL}/api/model-control/prices`, {
    method: "PUT",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(input),
  });
}

export async function deleteModelPrice(modelId: string): Promise<void> {
  const response = await fetch(
    `${API_URL}/api/model-control/prices?model_id=${encodeURIComponent(modelId)}`,
    { method: "DELETE" }
  );
  if (!response.ok) throw new Error(`API ${response.status} ${response.statusText}`);
}

export async function setPriceCurrency(currency: string): Promise<string> {
  const payload = await fetchJson<{ currency: string }>(
    `${API_URL}/api/model-control/prices/currency`,
    {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ currency }),
    }
  );
  return payload.currency;
}

export function usageCsvUrl(options?: {
  start?: string;
  end?: string;
  status?: string;
  search?: string;
  agent?: string;
  model?: string;
  provider?: string;
  account_name?: string;
  client_name?: string;
  protocol?: string;
  tenant_id?: string;
  key_id?: string;
}): string {
  const params = new URLSearchParams();
  for (const [key, value] of Object.entries(options ?? {})) {
    if (value !== undefined && value !== "") params.set(key, String(value));
  }
  return `${API_URL}/api/model-control/usage.csv?${params.toString()}`;
}

export async function downloadUsageCsv(options?: {
  start?: string;
  end?: string;
  status?: string;
  search?: string;
  agent?: string;
  model?: string;
  provider?: string;
  account_name?: string;
  client_name?: string;
  protocol?: string;
  tenant_id?: string;
  key_id?: string;
}): Promise<void> {
  const url = usageCsvUrl(options);
  if (window.pywebview) {
    const save = window.pywebview.api?.save_usage_csv;
    if (!save) throw new Error("桌面导出接口未就绪，请稍后重试");
    const result = await save(url, "opentalos-usage.csv");
    if (result?.saved || result?.cancelled) return;
    throw new Error(result?.error ?? "CSV export failed");
  }
  const response = await fetch(url, { cache: "no-store" });
  if (!response.ok) {
    throw new Error(`CSV export failed: ${response.status} ${response.statusText}`);
  }
  const blob = await response.blob();
  const href = URL.createObjectURL(blob);
  const anchor = document.createElement("a");
  anchor.href = href;
  anchor.download = "opentalos-usage.csv";
  anchor.style.display = "none";
  document.body.appendChild(anchor);
  anchor.click();
  anchor.remove();
  window.setTimeout(() => URL.revokeObjectURL(href), 1000);
}

export async function fetchUsageSummary(): Promise<UsageSummary> {
  return fetchJson<UsageSummary>(`${API_URL}/api/model-control/usage`, {
    cache: "no-store",
  });
}

export interface AlertSettings {
  enabled: boolean;
  daily_cost: number | null;
  daily_tokens: number | null;
  quota_percent: number | null;
  webhook_url: string | null;
  channels_json: string;
  reset_reminder: boolean | number;
  task_done_reminder: boolean | number;
  balance_threshold: number | null;
  reset_hours: number;
  task_done_delay_minutes: number;
  updated_at: string;
}

export interface UsageAlert {
  id: string;
  dedupe_key: string;
  severity: "warning" | "critical";
  message: string;
  created_at: string;
  acknowledged_at: string | null;
}

export async function getAlertSettings(): Promise<AlertSettings> {
  return fetchJson<{ settings: AlertSettings }>(
    `${API_URL}/api/model-control/alerts/settings`,
    { cache: "no-store" }
  ).then((data) => data.settings);
}

export async function updateAlertSettings(
  input: Partial<{
    enabled: boolean;
    daily_cost: number;
    daily_tokens: number;
    quota_percent: number;
    webhook_url: string;
    channels_json: string;
    reset_reminder: boolean;
    task_done_reminder: boolean;
    balance_threshold: number;
    reset_hours: number;
    task_done_delay_minutes: number;
  }>
): Promise<AlertSettings> {
  return fetchJson<{ settings: AlertSettings }>(
    `${API_URL}/api/model-control/alerts/settings`,
    {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(input),
    }
  ).then((data) => data.settings);
}

export async function listUsageAlerts(limit = 50): Promise<UsageAlert[]> {
  return fetchJson<{ alerts: UsageAlert[] }>(
    `${API_URL}/api/model-control/alerts?limit=${limit}`,
    { cache: "no-store" }
  ).then((data) => data.alerts);
}

export async function checkUsageAlerts(): Promise<{
  created: UsageAlert[];
  alerts: UsageAlert[];
}> {
  return fetchJson(`${API_URL}/api/model-control/alerts/check`, {
    method: "POST",
  });
}

export async function acknowledgeUsageAlert(alertId: string): Promise<void> {
  await fetchJson(`${API_URL}/api/model-control/alerts/${alertId}/ack`, {
    method: "POST",
  });
}

export interface OtlpSettings {
  enabled: boolean;
  endpoint: string | null;
  headers_json: string | null;
  batch_size: number;
  last_export_at: string | null;
  updated_at: string;
}

export async function getOtlpSettings(): Promise<OtlpSettings> {
  return fetchJson<{ settings: OtlpSettings }>(
    `${API_URL}/api/model-control/otlp/settings`,
    { cache: "no-store" }
  ).then((data) => data.settings);
}

export async function updateOtlpSettings(
  input: Partial<{
    enabled: boolean;
    endpoint: string;
    headers_json: string;
    batch_size: number;
  }>
): Promise<OtlpSettings> {
  return fetchJson<{ settings: OtlpSettings }>(
    `${API_URL}/api/model-control/otlp/settings`,
    {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(input),
    }
  ).then((data) => data.settings);
}

export async function exportUsageOtlp(since?: string): Promise<{
  exported: number;
  batches: number;
  since: string;
}> {
  return fetchJson(`${API_URL}/api/model-control/otlp/export`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(since ? { since } : {}),
  });
}


export interface UsageRequestSummary {
  requests: number;
  input_tokens: number;
  output_tokens: number;
  cached_tokens: number;
  cache_write_tokens: number;
  reasoning_tokens: number;
  total_tokens: number;
  cost_usd: number;
  unpriced_requests?: number;
  duration_ms: number;
  timed_output_tokens?: number;
  cache_hit_rate: number;
  gateway_requests: number;
  session_requests: number;
}

export interface UsageRequestPage {
  requests: GatewayRequest[];
  total: number;
  limit: number;
  offset: number;
  summary: UsageRequestSummary;
}

export async function listUsageRequests(options?: {
  start?: string;
  end?: string;
  status?: string;
  search?: string;
  agent?: string;
  model?: string;
  provider?: string;
  protocol?: string;
  tenant_id?: string;
  key_id?: string;
  sort?: string;
  order?: "asc" | "desc";
  limit?: number;
  offset?: number;
}): Promise<UsageRequestPage> {
  const params = new URLSearchParams();
  for (const [key, value] of Object.entries(options ?? {})) {
    if (value !== undefined && value !== "") params.set(key, String(value));
  }
  return fetchJson<UsageRequestPage>(
    `${API_URL}/api/model-control/usage/requests?${params.toString()}`,
    { cache: "no-store" }
  );
}

export interface UsageReportBucket {
  bucket: string;
  requests: number;
  total_tokens: number;
  output_tokens: number;
  cached_tokens: number;
  duration_ms: number;
  cost_usd: number;
}

export interface UsageReportSeriesRow {
  bucket: string;
  model_resolved: string | null;
  provider: string | null;
  client_name: string | null;
  requests: number;
  total_tokens: number;
  input_tokens: number;
  output_tokens: number;
  cached_tokens: number;
  duration_ms: number;
  /** Only gateway calls have timing; output speed uses these two. */
  gateway_output_tokens?: number;
  gateway_duration_ms?: number;
  cost_usd: number;
}

export interface UsageReport {
  summary: UsageRequestSummary;
  hourly: UsageReportBucket[];
  daily: UsageReportBucket[];
  heatmap: UsageReportBucket[];
  daily_series: UsageReportSeriesRow[];
  hourly_series: UsageReportSeriesRow[];
  filters?: { agents: string[]; models: string[] };
  breakdown: Array<{
    model_resolved: string | null;
    provider: string | null;
    account_name: string | null;
    client_name: string | null;
    requests: number;
    total_tokens: number;
    cached_tokens: number;
    cost_usd: number;
  }>;
}

export async function fetchUsageReport(options?: {
  start?: string;
  end?: string;
  status?: string;
  search?: string;
  agent?: string;
  model?: string;
  provider?: string;
  protocol?: string;
  tenant_id?: string;
  key_id?: string;
}): Promise<UsageReport> {
  const params = new URLSearchParams();
  for (const [key, value] of Object.entries(options ?? {})) {
    if (value !== undefined && value !== "") params.set(key, String(value));
  }
  return fetchJson<UsageReport>(
    `${API_URL}/api/model-control/usage/report?${params.toString()}`,
    { cache: "no-store" }
  );
}

export interface UsageSessionRow {
  id: string;
  session_id: string;
  agent: string;
  source: string;
  title: string;
  project: string;
  models: string[];
  model_tokens?: Record<string, number>;
  model_costs?: Record<string, number>;
  cwd?: string;
  file?: string;
  size_bytes?: number;
  requests: number;
  tokens: number | null;
  input_tokens: number;
  output_tokens: number;
  cached_tokens: number;
  cache_write_tokens?: number;
  cost_usd: number;
  active_seconds: number;
  messages: number;
  user_messages: number;
  assistant_messages: number;
  tool_calls: number;
  started_at: string;
  finished_at: string;
}

export interface UsageSessionsResponse {
  metadata_ready?: boolean;
  summary: {
    sessions: number;
    tokens: number;
    total_tokens: number;
    input_tokens: number;
    output_tokens: number;
    cached_tokens: number;
    cache_write_tokens: number;
    cost_usd: number;
    active_seconds: number;
    projects: number;
    unpriced_models: number;
    unpriced_requests: number;
  };
  filters: { agents: string[]; models: string[]; projects: string[] };
  daily: Array<{ day: string; requests: number; sessions: number; tokens: number; total_tokens: number; input_tokens: number; output_tokens: number; cached_tokens: number; cache_write_tokens: number; cost_usd: number; duration_ms: number }>;
  hourly: Array<{ weekday: string; hour: number; requests: number; sessions: number; tokens: number }>;
  models: Array<{ model: string; sessions: number; requests: number; tokens: number; cost_usd: number }>;
  projects: Array<{ project: string; sessions: number; tokens: number; cost_usd: number }>;
  sessions: UsageSessionRow[];
  total: number;
  shape: Array<{ label: string; sessions: number }>;
  skills: Array<{ name: string; calls: number; sessions: number; last_used: string; agents: string[]; projects: string[] }>;
  tools: Array<{ name: string; calls: number; sessions: number; share: number }>;
  tool_series: Array<{ week: string; tool: string; calls: number }>;
}

export async function fetchUsageSessions(options?: {
  start?: string;
  end?: string;
  agent?: string;
  model?: string;
  provider?: string;
  project?: string;
  search?: string;
  limit?: number;
  offset?: number;
}): Promise<UsageSessionsResponse> {
  const params = new URLSearchParams();
  for (const [key, value] of Object.entries(options ?? {})) {
    if (value !== undefined && value !== "") params.set(key, String(value));
  }
  return fetchJson<UsageSessionsResponse>(
    `${API_URL}/api/model-control/usage/sessions?${params.toString()}`,
    { cache: "no-store" }
  );
}

export interface UsageContextAgent {
  agent: string;
  requests: number;
  avg_context: number;
  max_context: number;
  cached_tokens: number;
  cache_hit_rate: number;
  cost_usd: number;
  compactions: number;
  compaction_threshold: number | null;
}

export interface UsageContextResponse {
  agents: UsageContextAgent[];
  gateway_contexts: Array<{
    model_resolved: string;
    provider: string | null;
    account_name: string | null;
    requests: number;
    avg_input_tokens: number;
    max_input_tokens: number;
    context_window: number;
  }>;
  prompts_available: boolean;
}

export async function fetchUsageContext(options?: {
  start?: string;
  end?: string;
  provider?: string;
}): Promise<UsageContextResponse> {
  const params = new URLSearchParams();
  for (const [key, value] of Object.entries(options ?? {})) {
    if (value !== undefined && value !== "") params.set(key, String(value));
  }
  return fetchJson<UsageContextResponse>(
    `${API_URL}/api/model-control/usage/context?${params.toString()}`,
    { cache: "no-store" }
  );
}


export async function addRoutingIntent(
  groupId: string,
  input: { name: string; keywords: string; target: string }
): Promise<RoutingGroup> {
  return fetchJson<RoutingGroup>(
    `${API_URL}/api/model-control/routing-groups/${groupId}/intents`,
    {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(input),
    }
  );
}

export async function deleteRoutingIntent(
  groupId: string,
  intentId: string
): Promise<RoutingGroup> {
  return fetchJson<RoutingGroup>(
    `${API_URL}/api/model-control/routing-groups/${groupId}/intents/${intentId}`,
    { method: "DELETE" }
  );
}
