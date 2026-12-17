// @vitest-environment jsdom

import { render, screen } from "@testing-library/react";
import { describe, expect, test } from "vitest";

import { EvalTabs, resolveEvalView } from "./eval-tabs";

describe("evaluation center tabs", () => {
  test("evaluation center defaults to the LLM view", () => {
    expect(resolveEvalView(null)).toBe("llm");
    expect(resolveEvalView("llm")).toBe("llm");
    expect(resolveEvalView("agent")).toBe("agent");
    // Legacy links keep resolving.
    expect(resolveEvalView("custom")).toBe("custom");
    expect(resolveEvalView("agentrl")).toBe("agentrl");
    expect(resolveEvalView("advanced")).toBe("advanced");
  });

  test("links point to /eval for LLM and ?scope=agent for Agent", () => {
    render(<EvalTabs active="llm" />);
    expect(screen.getByRole("link", { name: "大模型评估" })).toHaveAttribute(
      "href",
      "/eval"
    );
    expect(screen.getByRole("link", { name: "Agent 评估" })).toHaveAttribute(
      "href",
      "/eval?scope=agent"
    );
  });
});
