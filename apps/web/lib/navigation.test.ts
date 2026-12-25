import { describe, expect, test } from "vitest";

import {
  AGENTRL_NAV_ITEMS,
  NAVIGATION_GROUPS,
  isNavigationItemActive,
  navigationItemForPath,
} from "./navigation";

describe("Magpie navigation", () => {
  test("covers all requested sidebar groups", () => {
    expect(NAVIGATION_GROUPS.map((group) => group.label)).toEqual([
      "使用",
      "工作台",
      "观测",
    ]);
    expect(
      NAVIGATION_GROUPS.flatMap((group) => group.items.map((item) => item.label))
    ).toEqual([
      "新对话",
      "Agent",
      "本机会话",
      "知识库",
      "资源库",
      "DeepResearch",
      "AgentRL",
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
      section: "使用",
      label: "新对话",
    });
  });

  test("resolves breadcrumb metadata for nested paths", () => {
    expect(AGENTRL_NAV_ITEMS.map((item) => item.label)).toEqual([
      "总览",
      "轨迹接入",
      "数据集与奖励",
      "训练任务",
      "评估与发布",
      "运行环境",
    ]);
    expect(navigationItemForPath("/agentrl/evals")).toEqual({
      section: "工作台",
      label: "评估与发布",
    });
    expect(isNavigationItemActive("/eval", "/eval?scope=agentrl")).toBe(true);
    expect(isNavigationItemActive("/agentrl", "/eval?scope=agentrl")).toBe(
      false
    );
    expect(navigationItemForPath("/eval")).toEqual({
      section: "工作台",
      label: "评估中心",
    });
    expect(navigationItemForPath("/billing")).toEqual({
      section: "观测",
      label: "计费",
    });
    expect(navigationItemForPath("/agentrl/capture")).toEqual({
      section: "工作台",
      label: "轨迹接入",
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
      section: "资源库",
      label: "技能",
    });
    expect(navigationItemForPath("/")).toEqual({
      section: "使用",
      label: "新对话",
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
