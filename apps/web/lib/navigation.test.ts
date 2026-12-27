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
      "控制台",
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
      "模型与供应商",
      "本地网关",
      "路由",
      "用量与成本",
      "评估中心",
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
      section: "控制台",
      label: "评估中心",
    });
    expect(navigationItemForPath("/providers")).toEqual({
      section: "控制台",
      label: "模型与供应商",
    });
    expect(navigationItemForPath("/gateway")).toEqual({
      section: "控制台",
      label: "本地网关",
    });
    expect(navigationItemForPath("/usage")).toEqual({
      section: "控制台",
      label: "用量与成本",
    });
    expect(navigationItemForPath("/billing")).toBeNull();
    expect(navigationItemForPath("/routing-groups/demo")).toEqual({
      section: "设置",
      label: "路由组",
    });
    expect(navigationItemForPath("/routing")).toEqual({
      section: "控制台",
      label: "路由",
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
