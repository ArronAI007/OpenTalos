import { describe, expect, test } from "vitest";

import { buildAgentTrace, roundSegments } from "@/lib/agent-trace";
import type { UiMessage } from "@/lib/chat-events";

const messages: UiMessage[] = [
  { kind: "user", id: "u1", content: "hi", completedAt: 1000 },
  { kind: "reasoning", id: "r1", content: "think", at: 1500 },
  { kind: "tool", id: "t1", name: "bash", arguments: {}, result: "ok", ok: true, at: 2000 },
  { kind: "assistant", id: "a1", content: "done", completedAt: 4000 },
  { kind: "user", id: "u2", content: "again", completedAt: 5000 },
  { kind: "assistant", id: "a2", content: "ok", completedAt: 8000 },
];

describe("agent trace", () => {
  test("groups rounds and counts work", () => {
    const trace = buildAgentTrace(messages);
    expect(trace.rounds).toHaveLength(2);
    expect(trace.toolCalls).toBe(1);
    expect(trace.assistantMessages).toBe(2);
    expect(trace.durationMs).toBe(6000);
    expect(trace.rounds[0].start).toBe(1000);
    expect(trace.rounds[0].end).toBe(4000);
  });

  test("segments map roles to input/model/tool", () => {
    const trace = buildAgentTrace(messages);
    expect(roundSegments(trace.rounds[0]).map((item) => item.kind)).toEqual([
      "input", "model", "tool", "model",
    ]);
    expect(roundSegments(trace.rounds[0]).map((item) => item.duration)).toEqual([
      1, 500, 500, 2000,
    ]);
  });
});
