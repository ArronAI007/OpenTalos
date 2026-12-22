import { afterEach, describe, expect, test, vi } from "vitest";

import { createRoutingGroup, updateRoutingGroup } from "@/lib/model-control-api";

afterEach(() => {
  vi.unstubAllGlobals();
});

function stubFetch() {
  const calls: Array<{ url: string; init?: RequestInit }> = [];
  const fetchMock = vi.fn(async (url: string, init?: RequestInit) => {
    calls.push({ url, init });
    return {
      ok: true,
      json: async () => ({
        id: "g1",
        name: "g",
        mode: "order",
        sticky: true,
        preference: "cheapest",
        intent_model: null,
        created_at: "",
        updated_at: "",
        members: [],
        intents: [],
      }),
    } as Response;
  });
  vi.stubGlobal("fetch", fetchMock);
  return calls;
}

describe("routing group preference", () => {
  test("createRoutingGroup includes preference", async () => {
    const calls = stubFetch();
    await createRoutingGroup({
      name: "g",
      mode: "order",
      members: [{ target: "openai/A/gpt-4o", weight: 1 }],
      sticky: true,
      preference: "cheapest",
    });
    const body = JSON.parse(String(calls[0].init?.body));
    expect(body.preference).toBe("cheapest");
  });

  test("updateRoutingGroup includes preference", async () => {
    const calls = stubFetch();
    await updateRoutingGroup("g1", { preference: "fastest" });
    const body = JSON.parse(String(calls[0].init?.body));
    expect(body.preference).toBe("fastest");
  });
});
