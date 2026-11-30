import { describe, expect, test } from "vitest";

import {
  NAVIGATION_GROUPS,
  navigationItemForPath,
} from "./navigation";

describe("Magpie navigation", () => {
  test("covers all requested sidebar groups", () => {
    expect(NAVIGATION_GROUPS.map((group) => group.label)).toEqual([
      "使用",
      "OpenTalos",
      "模型",
      "观测",
      "扩展",
    ]);
    expect(
      NAVIGATION_GROUPS.flatMap((group) => group.items.map((item) => item.label))
    ).toEqual([
      "Agent",
      "会话",
      "资源库",
      "对话",
      "Skills",
      "MCP",
      "记忆",
      "运行记录",
      "Agent 评估",
      "AgentRL",
      "DeepResearch",
      "安全与共享",
      "供应商",
      "路由",
      "路由组",
      "网关",
      "用量",
      "脱敏",
      "插件",
    ]);
  });

  test("resolves breadcrumb metadata for nested paths", () => {
    expect(navigationItemForPath("/routing-groups/demo")).toEqual({
      section: "模型",
      label: "路由组",
    });
    expect(navigationItemForPath("/skills/date")).toEqual({
      section: "OpenTalos",
      label: "Skills",
    });
    expect(navigationItemForPath("/")).toEqual({
      section: "OpenTalos",
      label: "对话",
    });
  });
});
