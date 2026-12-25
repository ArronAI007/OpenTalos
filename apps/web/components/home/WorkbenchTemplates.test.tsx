// @vitest-environment jsdom

import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { expect, test, vi } from "vitest";

import { WORKBENCH_TEMPLATES } from "@/lib/workbench-templates";
import { WorkbenchTemplates } from "./WorkbenchTemplates";

test("renders workbench scenario templates and reports picks", async () => {
  const onPick = vi.fn();
  render(<WorkbenchTemplates onPick={onPick} />);

  expect(screen.getByText("场景模板")).toBeInTheDocument();
  expect(screen.getAllByRole("button")).toHaveLength(WORKBENCH_TEMPLATES.length);
  await userEvent.click(screen.getByRole("button", { name: /调研报告/ }));
  expect(onPick).toHaveBeenCalledWith(WORKBENCH_TEMPLATES[0]);
});

test("supports starting a template directly when onStart is provided", async () => {
  const onPick = vi.fn();
  const onStart = vi.fn();
  render(<WorkbenchTemplates onPick={onPick} onStart={onStart} />);

  expect(screen.getAllByRole("button", { name: "直接开始" })).toHaveLength(WORKBENCH_TEMPLATES.length);
  await userEvent.click(screen.getAllByRole("button", { name: "直接开始" })[0]);
  expect(onStart).toHaveBeenCalledWith(WORKBENCH_TEMPLATES[0]);
  expect(onPick).not.toHaveBeenCalled();
});
