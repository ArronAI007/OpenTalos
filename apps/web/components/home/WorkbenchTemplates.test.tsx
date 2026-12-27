// @vitest-environment jsdom

import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { expect, test, vi } from "vitest";

import { WORKBENCH_CATEGORIES } from "@/lib/workbench-templates";
import { WorkbenchCategories, WorkbenchSuggestions } from "./WorkbenchTemplates";

test("renders workbench categories and switches the active category", async () => {
  const onChange = vi.fn();
  const { rerender } = render(
    <WorkbenchCategories activeId="doc" onChange={onChange} />
  );

  expect(screen.getAllByRole("tab")).toHaveLength(WORKBENCH_CATEGORIES.length);
  expect(screen.getByRole("tab", { name: "创作文档" })).toHaveAttribute("aria-selected", "true");
  await userEvent.click(screen.getByRole("tab", { name: "分析数据" }));
  expect(onChange).toHaveBeenCalledWith("data");

  rerender(<WorkbenchCategories activeId="data" onChange={onChange} />);
  expect(screen.getByRole("tab", { name: "分析数据" })).toHaveAttribute("aria-selected", "true");
});

test("renders suggestion prompts and reports picks and direct starts", async () => {
  const category = WORKBENCH_CATEGORIES[0];
  const onPick = vi.fn();
  const onStart = vi.fn();
  render(<WorkbenchSuggestions category={category} onPick={onPick} onStart={onStart} />);

  expect(screen.getByText("试试这些")).toBeInTheDocument();
  await userEvent.click(screen.getByRole("button", { name: `填入：${category.templates[0].example}` }));
  expect(onPick).toHaveBeenCalledWith(category.templates[0]);

  await userEvent.click(
    screen.getByRole("button", { name: `直接开始：${category.templates[0].example}` })
  );
  expect(onStart).toHaveBeenCalledWith(category.templates[0]);
});
