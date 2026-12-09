// @vitest-environment jsdom

import { render, screen } from "@testing-library/react";
import { beforeEach, expect, test, vi } from "vitest";

import { listTasks } from "@/lib/api";
import type { Task } from "@/lib/api";
import { HomeRecent } from "./HomeRecent";

vi.mock("next/link", () => ({
  default: ({ href, children, ...rest }: { href: string; children: React.ReactNode }) => (
    <a href={href} {...rest}>
      {children}
    </a>
  ),
}));

vi.mock("@/lib/api", () => ({ listTasks: vi.fn() }));

const now = new Date();
const task: Task = {
  id: "task-1",
  title: "继续排查登录问题",
  agent_type: "react",
  updated_at: now.toISOString(),
  pinned: false,
  starred: false,
  archived: false,
  project_id: null,
};

beforeEach(() => {
  vi.mocked(listTasks).mockResolvedValue([task]);
});

test("links the home page to recent conversations", async () => {
  render(<HomeRecent />);

  expect(await screen.findByText("最近对话")).toBeInTheDocument();
  expect(await screen.findByRole("link", { name: /继续排查登录问题/ })).toHaveAttribute(
    "href",
    "/t/task-1"
  );
});
