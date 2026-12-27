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

  test("uses simple-mode labels aligned with the simplified sidebar", () => {
    expect(breadcrumbForPath("/", null, "simple")).toEqual({ section: "工作台", label: "新建任务" });
    expect(breadcrumbForPath("/conversations", null, "simple")).toEqual({ section: "工作台", label: "历史会话" });
    expect(breadcrumbForPath("/deepresearch", null, "simple")).toEqual({ section: "工作台", label: "深度研究" });
    expect(breadcrumbForPath("/skills/date", null, "simple")).toEqual({ section: "工作台", label: "专家·技能·连接器" });
    expect(breadcrumbForPath("/projects", null, "simple")).toEqual({ section: "工作台", label: "项目与文件" });
    expect(breadcrumbForPath("/t/task-1", "排查登录失败", "simple")).toEqual({
      section: "工作台",
      label: "排查登录失败",
    });
  });
});
