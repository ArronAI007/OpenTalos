// @vitest-environment jsdom

import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, expect, test, vi } from "vitest";

import type { UiMessage } from "@/lib/chat-events";
import { saveExport } from "@/lib/exporters";
import { copyText } from "@/lib/clipboard";
import { TaskArtifactsPanel } from "./TaskArtifactsPanel";

vi.mock("@/lib/exporters", async (importOriginal) => {
  const actual = await importOriginal<typeof import("@/lib/exporters")>();
  return { ...actual, saveExport: vi.fn() };
});

vi.mock("@/lib/clipboard", () => ({ copyText: vi.fn().mockResolvedValue(true) }));

const messages: UiMessage[] = [
  {
    kind: "assistant",
    id: "a1",
    content: "## 报告\n\n```csv\nname,value\na,1\n```",
  },
];

beforeEach(() => {
  vi.mocked(saveExport).mockReset();
  vi.mocked(copyText).mockClear();
});

test("shows empty hint when there are no artifacts", () => {
  render(<TaskArtifactsPanel messages={[]} />);
  expect(screen.getByText("回复中的 Markdown 或代码块会出现在这里")).toBeInTheDocument();
});

test("lists artifacts, switches selection and exports markdown/csv/word", async () => {
  render(<TaskArtifactsPanel messages={messages} />);
  expect(screen.getByText("产物")).toBeInTheDocument();
  expect(screen.getByRole("button", { name: /CSV · CSV #1/ })).toBeInTheDocument();

  // 默认展示最新产物（这里是 CSV 代码块）；导出 CSV 后再切换到 Markdown 产物。
  await userEvent.click(screen.getByRole("button", { name: "CSV" }));
  expect(saveExport).toHaveBeenCalledWith(expect.objectContaining({ filename: "CSV-1.csv" }));
  await userEvent.click(screen.getByRole("button", { name: /MD · 报告/ }));

  await userEvent.click(screen.getByRole("button", { name: "Markdown" }));
  await userEvent.click(screen.getByRole("button", { name: "Word" }));
  expect(saveExport).toHaveBeenCalledTimes(3);

  await userEvent.click(screen.getByRole("button", { name: "复制" }));
  expect(copyText).toHaveBeenCalledWith("## 报告\n\n```csv\nname,value\na,1\n```");
});

test("filters artifacts by type", async () => {
  render(<TaskArtifactsPanel messages={messages} />);
  await userEvent.click(screen.getByRole("button", { name: "表格" }));
  expect(screen.getByRole("button", { name: /CSV · CSV #1/ })).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: /MD · 报告/ })).toBeNull();
  await userEvent.click(screen.getByRole("button", { name: "文档" }));
  expect(screen.getByRole("button", { name: /MD · 报告/ })).toBeInTheDocument();
});

test("close button calls onClose", async () => {
  const onClose = vi.fn();
  render(<TaskArtifactsPanel messages={messages} onClose={onClose} />);
  await userEvent.click(screen.getByRole("button", { name: "关闭产物面板" }));
  expect(onClose).toHaveBeenCalled();
});
