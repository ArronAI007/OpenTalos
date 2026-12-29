// @vitest-environment jsdom

import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, expect, test, vi } from "vitest";

import { createProject, createTask, deleteTask, listProjects, listTasks, updateTask } from "@/lib/api";
import type { Task } from "@/lib/api";
import { TaskList } from "./SidebarClient";

vi.mock("next/navigation", () => ({
  usePathname: () => "/",
  useRouter: () => ({ push: vi.fn() }),
}));

vi.mock("next/link", () => ({
  default: ({ href, children, ...rest }: { href: string; children: React.ReactNode }) => (
    <a href={href} {...rest}>
      {children}
    </a>
  ),
}));

vi.mock("@/lib/api", () => ({
  listTasks: vi.fn(),
  listProjects: vi.fn(),
  createTask: vi.fn(),
  deleteTask: vi.fn(),
  updateTask: vi.fn(),
  createProject: vi.fn(),
}));

const task: Task = {
  id: "task-1",
  title: "任务一",
  agent_type: "react",
  updated_at: "2026-12-09T12:00:00",
  pinned: false,
  starred: false,
  archived: false,
  project_id: null,
};

beforeEach(() => {
  localStorage.clear();
  vi.mocked(listTasks).mockResolvedValue([task]);
  vi.mocked(listProjects).mockResolvedValue([]);
  vi.mocked(createTask).mockReset();
  vi.mocked(deleteTask).mockReset();
  vi.mocked(updateTask).mockReset();
  vi.mocked(createProject).mockReset();
});

test("renders a compact recent-task list with dates and hover actions", async () => {
  render(<TaskList />);

  expect(await screen.findByText("最近")).toBeInTheDocument();
  expect(await screen.findByText("任务一")).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "搜索全部" })).toBeNull();
  expect(screen.getByRole("link", { name: "全部" })).toHaveAttribute("href", "/conversations");
  expect(screen.queryByRole("button", { name: /新建任务/ })).not.toBeInTheDocument();

  const toggle = screen.getByRole("button", { name: /最近/ });
  expect(toggle).toHaveAttribute("aria-expanded", "true");
  await userEvent.setup().click(toggle);
  expect(toggle).toHaveAttribute("aria-expanded", "false");
  expect(screen.queryByText("任务一")).not.toBeInTheDocument();
});
