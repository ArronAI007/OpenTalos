import { describe, expect, test } from "vitest";

import { modelConfigLabel, modelConfigStatus } from "./use-model-config";

describe("model config status", () => {
  test("distinguishes loading, configured and missing states", () => {
    expect(modelConfigStatus(undefined)).toBe("loading");
    expect(modelConfigStatus(null)).toBe("missing");
    expect(modelConfigStatus("  ")).toBe("missing");
    expect(modelConfigStatus("openai/gpt-5")).toBe("configured");
  });

  test("labels loading and unavailable states without claiming the model is missing", () => {
    expect(modelConfigLabel("loading", null)).toBe("正在检测模型");
    expect(modelConfigLabel("unknown", null)).toBe("模型状态不可用");
    expect(modelConfigLabel("missing", null)).toBe("模型未配置");
    expect(modelConfigLabel("configured", "deepseek-flash")).toBe("deepseek-flash");
  });
});
