import { describe, expect, test } from "vitest";

import { breadcrumbForPath } from "./breadcrumb";

describe("breadcrumbForPath", () => {
  test("uses the task title on task pages", () => {
    expect(breadcrumbForPath("/t/task-1", "排查登录失败")).toEqual({
      section: "工作台",
      label: "排查登录失败",
    });
  });

  test("falls back to the navigation label while the task title loads", () => {
    expect(breadcrumbForPath("/t/task-1", null)).toEqual({
      section: "工作台",
      label: "新建任务",
    });
  });

  test("keeps other navigation labels unchanged", () => {
    expect(breadcrumbForPath("/usage", "ignored")).toEqual({
      section: "控制台",
      label: "用量与成本",
    });
    expect(breadcrumbForPath("/conversations", null)).toEqual({
      section: "工作台",
      label: "历史会话",
    });
    expect(breadcrumbForPath("/experts", null)).toEqual({
      section: "工作台",
      label: "专家·技能·连接器",
    });
    expect(breadcrumbForPath("/skills/date", null)).toEqual({
      section: "工作台",
      label: "专家·技能·连接器",
    });
    expect(breadcrumbForPath("/projects", null)).toEqual({
      section: "工作台",
      label: "项目与文件",
    });
  });
});
