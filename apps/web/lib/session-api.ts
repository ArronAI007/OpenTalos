import { API_URL } from "./api";
import { parseSseBlock } from "./chat-events";

export type SessionStatus =
  | "idle"
  | "running"
  | "waiting_approval"
  | "tool_running"
  | "completed"
  | "failed"
  | "cancelled";

export interface SessionUsage {
  input_tokens: number;
  output_tokens: number;
  cached_tokens: number;
  reasoning_tokens: number;
  total_tokens: number;
  cost_usd: number;
  cost_currency: string;
  requests: number;
}

export interface AgentSession {
  id: string;
  task_id: string;
  agent_id: string | null;
  status: SessionStatus;
  current_turn_id: string | null;
  created_at: string;
  updated_at: string;
  ended_at: string | null;
  error: string | null;
  metadata: Record<string, unknown> | null;
  usage: {
    currency: string;
    totals: SessionUsage;
    breakdown: Array<
      SessionUsage & {
        provider: string | null;
        model: string | null;
      }
    >;
  };
}

export interface SessionEvent {
  id: string;
  session_id: string;
  sequence: number;
  turn_id: string | null;
  agent_run_id: string | null;
  request_id: string | null;
  type: string;
  payload: Record<string, unknown>;
  created_at: string;
}

export async function listTaskSessions(taskId: string): Promise<AgentSession[]> {
  const response = await fetch(
    `${API_URL}/api/sessions?task_id=${encodeURIComponent(taskId)}&limit=5`,
    { cache: "no-store" }
  );
  if (!response.ok) throw new Error(`API ${response.status}`);
  return ((await response.json()) as { sessions: AgentSession[] }).sessions;
}

export async function getSession(sessionId: string): Promise<AgentSession> {
  const response = await fetch(
    `${API_URL}/api/sessions/${encodeURIComponent(sessionId)}`,
    { cache: "no-store" }
  );
  if (!response.ok) throw new Error(`API ${response.status}`);
  return ((await response.json()) as { session: AgentSession }).session;
}

export async function getSessionEvents(
  sessionId: string,
  after = 0
): Promise<SessionEvent[]> {
  const response = await fetch(
    `${API_URL}/api/sessions/${encodeURIComponent(sessionId)}/events?after=${after}`,
    { cache: "no-store" }
  );
  if (!response.ok) throw new Error(`API ${response.status}`);
  return ((await response.json()) as { events: SessionEvent[] }).events;
}

export async function cancelSession(sessionId: string): Promise<void> {
  const response = await fetch(
    `${API_URL}/api/sessions/${encodeURIComponent(sessionId)}/cancel`,
    { method: "POST" }
  );
  if (!response.ok) throw new Error(`API ${response.status}`);
}

export async function streamSessionEvents(
  sessionId: string,
  after: number,
  onEvent: (event: SessionEvent) => void,
  signal: AbortSignal
): Promise<void> {
  const response = await fetch(
    `${API_URL}/api/sessions/${encodeURIComponent(sessionId)}/events/stream?after=${after}`,
    { signal }
  );
  if (!response.ok || !response.body) {
    throw new Error(`API ${response.status}`);
  }
  const reader = response.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";
  for (;;) {
    const { done, value } = await reader.read();
    if (done) break;
    buffer += decoder.decode(value, { stream: true });
    let cut: number;
    while ((cut = buffer.indexOf("\n\n")) >= 0) {
      const block = buffer.slice(0, cut);
      buffer = buffer.slice(cut + 2);
      const frame = parseSseBlock(block);
      if (frame) onEvent(frame.event as unknown as SessionEvent);
    }
  }
}

export interface CapabilityPolicy {
  id: string;
  kind: string;
  risk: string;
  enabled: boolean;
  approval: "never" | "always" | "session";
  sandbox: "none" | "workspace" | "required" | "inherit";
  source: "default" | "user" | "agent";
}

export interface GatewayRequestRow {
  id: string;
  model_requested: string;
  model_resolved: string | null;
  provider: string | null;
  account_name: string | null;
  status: string;
  input_tokens: number;
  output_tokens: number;
  cached_tokens: number;
  reasoning_tokens: number;
  total_tokens: number;
  cost_usd: number;
  cost_currency: string;
  attempt: number;
  billable: number;
  created_at: string;
}

export async function listSessions(options?: {
  taskId?: string;
  limit?: number;
}): Promise<AgentSession[]> {
  const params = new URLSearchParams();
  if (options?.taskId) params.set("task_id", options.taskId);
  params.set("limit", String(options?.limit ?? 50));
  const response = await fetch(`${API_URL}/api/sessions?${params.toString()}`, {
    cache: "no-store",
  });
  if (!response.ok) throw new Error(`API ${response.status}`);
  return ((await response.json()) as { sessions: AgentSession[] }).sessions;
}

export async function getSessionCapabilities(
  sessionId: string
): Promise<CapabilityPolicy[]> {
  const response = await fetch(
    `${API_URL}/api/sessions/${encodeURIComponent(sessionId)}/capabilities`,
    { cache: "no-store" }
  );
  if (!response.ok) throw new Error(`API ${response.status}`);
  return ((await response.json()) as { capabilities: CapabilityPolicy[] }).capabilities;
}

export async function updateSessionCapability(
  sessionId: string,
  capability: { id: string; enabled: boolean }
): Promise<CapabilityPolicy[]> {
  const response = await fetch(
    `${API_URL}/api/sessions/${encodeURIComponent(sessionId)}/capabilities`,
    {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ capabilities: [capability] }),
    }
  );
  if (!response.ok) throw new Error(`API ${response.status}`);
  return ((await response.json()) as { capabilities: CapabilityPolicy[] }).capabilities;
}

export async function listSessionRequests(
  sessionId: string
): Promise<GatewayRequestRow[]> {
  const response = await fetch(
    `${API_URL}/api/sessions/${encodeURIComponent(sessionId)}/requests`,
    { cache: "no-store" }
  );
  if (!response.ok) throw new Error(`API ${response.status}`);
  return ((await response.json()) as { requests: GatewayRequestRow[] }).requests;
}
