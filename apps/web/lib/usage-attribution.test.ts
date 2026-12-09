import { describe, expect, test } from "vitest";

import {
  canonicalModelName,
  canonicalModelNames,
  displayProvider,
  normalizeAgentName,
} from "./usage-attribution";

describe("usage attribution", () => {
  test("normalizes Gateway client names to Agent display names", () => {
    expect(normalizeAgentName("codex")).toBe("Codex");
    expect(normalizeAgentName("Codex")).toBe("Codex");
    expect(normalizeAgentName("opentalos-local")).toBe("OpenTalos");
    expect(normalizeAgentName("OpenTalos")).toBe("OpenTalos");
    expect(normalizeAgentName("pi")).toBe("Pi");
    expect(normalizeAgentName("claude-code")).toBe("Claude");
    expect(normalizeAgentName("custom-agent")).toBe("custom-agent");
  });

  test("normalizes provider labels and single model ids", () => {
    expect(displayProvider("deepseek")).toBe("DeepSeek");
    expect(displayProvider("openai")).toBe("OpenAI");
    expect(canonicalModelName("deepseek/DeepSeek/deepseek-flash")).toBe("deepseek-flash");
  });

  test("deduplicates bare and provider-prefixed model ids", () => {
    expect(
      canonicalModelNames(["deepseek/DeepSeek/deepseek-flash", "deepseek-flash"])
    ).toEqual(["deepseek-flash"]);
  });
});
