// @vitest-environment jsdom

import { render, screen } from "@testing-library/react";
import { describe, expect, test } from "vitest";

import { EvalTabs, resolveEvalView } from "./eval-tabs";

describe("evaluation center tabs", () => {
  test("evaluation center defaults to the Agent view", () => {
    expect(resolveEvalView(null)).toBe("agent");
    expect(resolveEvalView("llm")).toBe("agent");
    expect(resolveEvalView("agent")).toBe("agent");
    expect(resolveEvalView("custom")).toBe("custom");
    expect(resolveEvalView("advanced")).toBe("advanced");
  });

  test("links point to /eval for Agent evaluation", () => {
    render(<EvalTabs active="agent" />);
    expect(screen.getByRole("link", { name: "Agent 评估" })).toHaveAttribute("href", "/eval");
    expect(screen.queryByRole("link", { name: "大模型评估" })).toBeNull();
  });
});
