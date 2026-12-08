import { describe, expect, test } from "vitest";

import { translateSource } from "@/lib/use-localized-dom";

describe("translateSource", () => {
  test("exact labels", () => {
    expect(translateSource("界面语言")).toBe("Interface language");
    expect(translateSource("  界面语言  ")).toBe("  Interface language  ");
  });

  test("counts and relative times", () => {
    expect(translateSource("3 个会话")).toBe("3 sessions");
    expect(translateSource("12 次请求")).toBe("12 requests");
    expect(translateSource("5 分钟前")).toBe("5m ago");
    expect(translateSource("2 天前")).toBe("2d ago");
    expect(translateSource("共 8 项")).toBe("8 items");
    expect(translateSource("3 个账号 · 2 个启用")).toBe("3 accounts · 2 enabled");
  });

  test("returns null for untranslated text", () => {
    expect(translateSource("这是一段没有翻译的文案")).toBeNull();
    expect(translateSource("")).toBeNull();
  });
});
