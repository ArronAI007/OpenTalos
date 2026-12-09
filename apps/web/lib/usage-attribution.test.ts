import { describe, expect, test } from "vitest";

import { normalizeAgentName } from "./usage-attribution";

describe("usage attribution", () => {
  test("normalizes Gateway client names to Agent display names", () => {
    expect(normalizeAgentName("codex")).toBe("Codex");
    expect(normalizeAgentName("Codex")).toBe("Codex");
    expect(normalizeAgentName("opentalos-local")).toBe("OpenTalos");
    expect(normalizeAgentName("OpenTalos")).toBe("OpenTalos");
    expect(normalizeAgentName("pi")).toBe("Pi");
    expect(normalizeAgentName("custom-agent")).toBe("custom-agent");
  });
});
