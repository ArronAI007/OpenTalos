import { describe, expect, test } from "vitest";

import { modelConfigStatus } from "./use-model-config";

describe("model config status", () => {
  test("distinguishes loading, configured and missing states", () => {
    expect(modelConfigStatus(undefined)).toBe("loading");
    expect(modelConfigStatus(null)).toBe("missing");
    expect(modelConfigStatus("  ")).toBe("missing");
    expect(modelConfigStatus("openai/gpt-5")).toBe("configured");
  });
});
