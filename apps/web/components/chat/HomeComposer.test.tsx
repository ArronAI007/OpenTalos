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

test("clicking a scenario template fills the composer prompt", async () => {
  render(<HomeComposer />);
  const textarea = screen.getByRole("textbox", { name: "输入消息" });
  expect(textarea).toHaveValue("");

  await userEvent.click(screen.getByRole("button", { name: /调研报告/ }));
  expect((textarea as HTMLTextAreaElement).value).toContain("请围绕以下主题做一份结构化调研报告");
});
