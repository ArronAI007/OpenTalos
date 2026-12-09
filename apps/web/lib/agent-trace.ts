import type { UiMessage } from "./chat-events";

export type TraceSegmentKind = "input" | "model" | "tool" | "other";

export interface TraceSegment {
  kind: TraceSegmentKind;
  label: string;
  duration: number;
}

export interface TraceRound {
  index: number;
  messages: UiMessage[];
  start?: number;
  end?: number;
}

export interface AgentTraceModel {
  rounds: TraceRound[];
  toolCalls: number;
  assistantMessages: number;
  durationMs: number;
}

function segmentKind(message: UiMessage): TraceSegmentKind {
  if (message.kind === "user") return "input";
  if (message.kind === "assistant" || message.kind === "reasoning" || message.kind === "suggestions") {
    return "model";
  }
  if (message.kind === "tool" || message.kind === "approval") return "tool";
  return "other";
}

export function traceSegmentLabel(message: UiMessage): string {
  if (message.kind === "tool") return message.name;
  if (message.kind === "approval") return message.name;
  if (message.kind === "user") return "用户";
  if (message.kind === "reasoning") return "思维";
  if (message.kind === "assistant") return "模型";
  return message.kind;
}

export function buildAgentTrace(messages: UiMessage[]): AgentTraceModel {
  const rounds: TraceRound[] = [];
  let current: TraceRound | null = null;
  for (const message of messages) {
    if (message.kind === "suggestions") continue;
    if (message.kind === "user" || current === null) {
      current = { index: rounds.length + 1, messages: [] };
      rounds.push(current);
    }
    current.messages.push(message);
  }
  let toolCalls = 0;
  let assistantMessages = 0;
  let first: number | undefined;
  let last: number | undefined;
  for (const round of rounds) {
    for (const message of round.messages) {
      if (message.kind === "tool") toolCalls += 1;
      if (message.kind === "assistant") assistantMessages += 1;
      if (message.kind === "user" || message.kind === "assistant") {
        const at = message.completedAt;
        if (at !== undefined) {
          if (first === undefined) first = at;
          last = at;
          if (message.kind === "user" && round.start === undefined) round.start = at;
          if (message.kind === "assistant") round.end = at;
        }
      }
    }
  }
  return {
    rounds,
    toolCalls,
    assistantMessages,
    durationMs: first !== undefined && last !== undefined ? Math.max(0, last - first) : 0,
  };
}

function timestamp(message: UiMessage): number | undefined {
  if (message.kind === "user" || message.kind === "assistant") return message.completedAt;
  if (message.kind === "tool" || message.kind === "reasoning") return message.at;
  return undefined;
}

export function roundSegments(round: TraceRound): TraceSegment[] {
  const messages = round.messages.filter((message) => message.kind !== "suggestions");
  const segments: TraceSegment[] = [];
  for (let index = 0; index < messages.length; index += 1) {
    const message = messages[index];
    if (index === 0) {
      segments.push({ kind: segmentKind(message), label: traceSegmentLabel(message), duration: 1 });
      continue;
    }
    const previous = timestamp(messages[index - 1]);
    const current = timestamp(message);
    const duration =
      previous !== undefined && current !== undefined ? Math.max(1, current - previous) : 1;
    segments.push({ kind: segmentKind(message), label: traceSegmentLabel(message), duration });
  }
  return segments;
}
