export const GATEWAY_URL =
  process.env.NEXT_PUBLIC_GATEWAY_URL ?? "http://127.0.0.1:3421";

export interface GatewayHealth {
  status: string;
  service: string;
}

export interface GatewayUsageBucket {
  input_tokens: number;
  output_tokens: number;
  cached_tokens: number;
  reasoning_tokens: number;
  total_tokens: number;
  cost_usd: number;
  requests: number;
}

export interface GatewayUsageSummary extends GatewayUsageBucket {
  currency: string;
  accounts: Array<GatewayUsageBucket & { provider: string; account_name: string }>;
  providers: Array<GatewayUsageBucket & { provider: string }>;
  clients: Array<GatewayUsageBucket & { client_name: string }>;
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

export interface GatewayRequest {
  id: string;
  created_at: string;
  finished_at: string | null;
  model_requested: string;
  model_resolved: string | null;
  provider: string | null;
  account_name: string | null;
  stream: boolean;
  client: string | null;
  client_name: string | null;
  status: string;
  http_status: number | null;
  duration_ms: number | null;
  input_tokens: number;
  output_tokens: number;
  total_tokens: number;
  cached_tokens?: number;
  cache_write_tokens?: number;
  reasoning_tokens?: number;
  reasoning_effort?: string | null;
  ttft_ms?: number | null;
  source?: "gateway" | "session" | string;
  context_window?: number | null;
  /** null = no price is known for this model (unpriced), never a fake 0. */
  cost_usd: number | null;
  unpriced?: boolean;
  cost_currency?: string;
  session_id?: string | null;
  turn_id?: string | null;
  agent_run_id?: string | null;
  attempt?: number;
  billable?: number;
  protocol?: string | null;
  usage_estimated?: boolean;
  tenant_id?: string | null;
  key_id?: string | null;
  error: string | null;
  routing_trace: Record<string, unknown> | null;
}

async function gatewayJson<T>(path: string): Promise<T> {
  const response = await fetch(`${GATEWAY_URL}${path}`, { cache: "no-store" });
  if (!response.ok) {
    throw new Error(`Gateway ${response.status} ${response.statusText}`);
  }
  return response.json() as Promise<T>;
}

export async function fetchGatewayHealth(): Promise<GatewayHealth> {
  return gatewayJson("/health");
}

export async function fetchGatewayUsage(): Promise<GatewayUsageSummary> {
  return gatewayJson("/v1/magpie/usage");
}

export async function listGatewayRequests(limit = 50): Promise<GatewayRequest[]> {
  return gatewayJson<{ requests: GatewayRequest[] }>(
    `/v1/magpie/requests?limit=${Math.max(1, Math.min(limit, 200))}`
  ).then((data) => data.requests);
}

export function gatewayEndpoint(path: string): string {
  return `${GATEWAY_URL.replace(/\/$/, "")}/${path.replace(/^\//, "")}`;
}
