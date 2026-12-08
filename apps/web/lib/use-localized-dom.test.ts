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

describe("dynamic templates", () => {
  test("common composed sentences", () => {
    expect(translateSource("已使用 3 次")).toBe("Used 3 times");
    expect(translateSource("还有 4 个")).toBe("4 more");
    expect(translateSource("5 次尝试")).toBe("5 attempts");
    expect(translateSource("12 个请求")).toBe("12 requests");
    expect(translateSource("第 2 / 3 页")).toBe("Page 2 / 3");
    expect(translateSource("（2 失败）")).toBe("(2 failed)");
    expect(translateSource("已导入：a、b")).toBe("Imported: a、b");
  });

  test("fragments split by React expressions", () => {
    expect(translateSource("已上传")).toBe("Uploaded");
    expect(translateSource("（")).toBe("(");
    expect(translateSource("字节）")).toBe(" bytes)");
  });
});

describe("quota pagination", () => {
  test("page with total rows", () => {
    expect(translateSource("第 1 / 4 页 · 共 37 条")).toBe("Page 1 / 4 · 37 rows");
  });
});
