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
