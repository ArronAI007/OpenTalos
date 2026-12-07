import { describe, expect, test } from "vitest";

import { REQUEST_COLUMNS } from "@/lib/usage-columns";

describe("request detail columns", () => {
  test("has 16 uniquely keyed columns", () => {
    expect(REQUEST_COLUMNS).toHaveLength(16);
    expect(new Set(REQUEST_COLUMNS.map((column) => column.key)).size).toBe(16);
  });

  test("never renders the same field twice", () => {
    const keys = REQUEST_COLUMNS.map((column) => column.key);
    expect(keys.filter((key) => key === "model_requested")).toHaveLength(1);
    expect(keys).not.toContain("sent_model");
  });

  test("keeps requested and resolved model as distinct columns", () => {
    const labels = REQUEST_COLUMNS.map((column) => column.label);
    expect(labels).toContain("请求模型");
    expect(labels).toContain("实际模型");
    expect(labels).not.toContain("发送模型");
  });
});
