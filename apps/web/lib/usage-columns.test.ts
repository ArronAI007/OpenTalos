import { describe, expect, test } from "vitest";

import { REQUEST_COLUMNS } from "@/lib/usage-columns";

describe("request detail columns", () => {
  test("has 18 uniquely keyed columns including embedding protocol and usage source", () => {
    expect(REQUEST_COLUMNS).toHaveLength(18);
    expect(new Set(REQUEST_COLUMNS.map((column) => column.key)).size).toBe(18);
    const labels = REQUEST_COLUMNS.map((column) => column.label);
    expect(labels).toContain("入口/协议");
    expect(labels).toContain("用量来源");
  });

  test("never renders the same field twice", () => {
    const keys = REQUEST_COLUMNS.map((column) => column.key);
    expect(keys.filter((key) => key === "model")).toHaveLength(1);
    expect(keys).not.toContain("model_requested");
    expect(keys).not.toContain("model_resolved");
    expect(keys).not.toContain("sent_model");
  });

  test("splits provider and account, and merges the model columns", () => {
    const labels = REQUEST_COLUMNS.map((column) => column.label);
    expect(labels).toContain("Provider");
    expect(labels).toContain("账号");
    expect(labels).toContain("模型");
    expect(labels).not.toContain("请求模型");
    expect(labels).not.toContain("实际模型");
  });
});
