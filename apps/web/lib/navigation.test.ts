import { describe, expect, test } from "vitest";

import {
  NAVIGATION_GROUPS,
  isNavigationItemActive,
  navigationItemForPath,
} from "./navigation";

describe("unified sidebar navigation", () => {
  test("lists every workbench and observability destination", () => {
    expect(NAVIGATION_GROUPS.map((group) => group.label)).toEqual([
      "工作台",
      "评估与观测",
    ]);
    expect(
      NAVIGATION_GROUPS.flatMap((group) => group.items.map((item) => item.label))
    ).toEqual([
      "助理",
      "专家·技能·连接器",
      "知识库",
      "项目与文件",
      "深度研究",
      "历史会话",
      "资源库",
      "评估中心",
      "用量",
      "计费",
    ]);
  });

  test("treats task pages as the chat section", () => {
    expect(isNavigationItemActive("/t/task-123", "/")).toBe(true);
    expect(isNavigationItemActive("/t/task-123", "/agents")).toBe(false);
    expect(isNavigationItemActive("/", "/")).toBe(true);
    expect(isNavigationItemActive("/conversations", "/conversations")).toBe(true);
    expect(navigationItemForPath("/t/task-123")).toEqual({
      section: "工作台",
      label: "新建任务",
    });
  });

  test("resolves breadcrumb metadata for nested paths", () => {
    expect(navigationItemForPath("/eval")).toEqual({
      section: "评估与观测",
      label: "评估中心",
    });
    expect(navigationItemForPath("/billing")).toEqual({
      section: "评估与观测",
      label: "计费",
    });
    expect(navigationItemForPath("/routing-groups/demo")).toEqual({
      section: "设置",
      label: "路由组",
    });
    expect(navigationItemForPath("/providers")).toEqual({
      section: "设置",
      label: "供应商",
    });
    expect(navigationItemForPath("/providers/import")).toEqual({
      section: "设置",
      label: "Provider 导入",
    });
    expect(navigationItemForPath("/subscriptions")).toEqual({
      section: "设置",
      label: "订阅账号",
    });
    expect(navigationItemForPath("/skills/date")).toEqual({
      section: "工作台",
      label: "专家·技能·连接器",
    });
    expect(navigationItemForPath("/")).toEqual({
      section: "工作台",
      label: "新建任务",
    });
    expect(navigationItemForPath("/privacy")).toEqual({
      section: "设置",
      label: "隐私与脱敏",
    });
    expect(navigationItemForPath("/plugins")).toEqual({
      section: "资源库",
      label: "OpenTalos 插件",
    });
  });
});
