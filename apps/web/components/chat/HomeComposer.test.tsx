// @vitest-environment jsdom

import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, expect, test, vi } from "vitest";

vi.mock("next/navigation", () => ({
  useRouter: () => ({ push: vi.fn() }),
}));
vi.mock("@/lib/api", () => ({
  createTask: vi.fn(),
  listCustomAgents: vi.fn().mockResolvedValue([]),
  uploadTaskAttachments: vi.fn().mockResolvedValue([]),
}));
vi.mock("@/lib/use-model-config", () => ({
  MODEL_REQUIRED_MESSAGE: "请先配置模型",
  modelConfigLabel: () => "自动模式",
  useModelConfig: () => ({
    status: "configured",
    ensureConfigured: vi.fn().mockResolvedValue(true),
  }),
}));
vi.mock("./ModelConfigNotice", () => ({ ModelConfigNotice: () => null }));

import { HomeComposer } from "./HomeComposer";

beforeEach(() => {
  localStorage.clear();
});

test("switching scenario category and clicking a suggestion fills the composer prompt", async () => {
  render(<HomeComposer />);
  const textarea = screen.getByRole("textbox", { name: "输入消息" });
  expect(textarea).toHaveValue("");
  expect(screen.getByRole("tab", { name: "创作文档" })).toHaveAttribute("aria-selected", "true");

  await userEvent.click(screen.getByRole("tab", { name: "调研分析" }));
  await userEvent.click(screen.getByRole("button", { name: "填入：做一份结构清晰的调研报告" }));
  expect((textarea as HTMLTextAreaElement).value).toContain("请围绕以下主题做一份结构化调研报告");
});
