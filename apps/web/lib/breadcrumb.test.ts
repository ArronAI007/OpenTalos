import { describe, expect, test } from "vitest";

import { breadcrumbForPath } from "./breadcrumb";

describe("breadcrumbForPath", () => {
  test("uses the task title on task pages", () => {
    expect(breadcrumbForPath("/t/task-1", "排查登录失败")).toEqual({
      section: "使用",
      label: "排查登录失败",
    });
  });

  test("falls back to the navigation label while the task title loads", () => {
    expect(breadcrumbForPath("/t/task-1", null)).toEqual({
      section: "使用",
      label: "新对话",
    });
  });

  test("keeps other navigation labels unchanged", () => {
    expect(breadcrumbForPath("/usage", "ignored")).toEqual({
      section: "观测",
      label: "用量",
    });
  });
});
