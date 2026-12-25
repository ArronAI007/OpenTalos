// @vitest-environment jsdom

import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, expect, test, vi } from "vitest";

import {
  createProject,
  deleteProjectFile,
  listProjectFiles,
  listProjects,
  uploadProjectFile,
} from "@/lib/api";
import ProjectsPage from "./page";

vi.mock("@/lib/api", () => ({
  createProject: vi.fn(),
  deleteProjectFile: vi.fn(),
  getProjectFile: vi.fn(),
  listProjectFiles: vi.fn(),
  listProjects: vi.fn(),
  uploadProjectFile: vi.fn(),
}));

beforeEach(() => {
  vi.mocked(listProjects).mockReset();
  vi.mocked(listProjectFiles).mockReset();
  vi.mocked(createProject).mockReset();
  vi.mocked(uploadProjectFile).mockReset();
  vi.mocked(deleteProjectFile).mockReset();
  vi.mocked(listProjects).mockResolvedValue([{ id: "p1", name: "Demo Project", created_at: "" }]);
  vi.mocked(listProjectFiles).mockResolvedValue([]);
});

test("lists projects and uploads a text file into the selected project", async () => {
  vi.mocked(uploadProjectFile).mockResolvedValue({
    id: "f1",
    project_id: "p1",
    name: "spec.md",
    mime_type: "text/markdown",
    size: 5,
    created_at: "",
  });

  render(<ProjectsPage />);
  expect((await screen.findAllByText("Demo Project")).length).toBeGreaterThan(0);
  expect(await screen.findByText("暂无文件")).toBeInTheDocument();

  await userEvent.upload(
    screen.getByLabelText("选择项目文件"),
    new File(["# spec"], "spec.md", { type: "text/markdown" }),
  );
  expect(await screen.findByText("spec.md")).toBeInTheDocument();
  expect(uploadProjectFile).toHaveBeenCalledWith("p1", {
    name: "spec.md",
    type: "text/markdown",
    content: "# spec",
  });
});

test("creates a project and deletes a project file", async () => {
  vi.mocked(createProject).mockResolvedValue({ id: "p2", name: "新项目", created_at: "" });
  vi.mocked(listProjectFiles).mockImplementation(async (id: string) =>
    id === "p2"
      ? [{ id: "f2", project_id: "p2", name: "a.txt", mime_type: "text/plain", size: 2, created_at: "" }]
      : [],
  );
  vi.mocked(deleteProjectFile).mockResolvedValue(undefined);

  render(<ProjectsPage />);
  await screen.findAllByText("Demo Project");
  await userEvent.type(screen.getByLabelText("新项目名称"), "新项目");
  await userEvent.click(screen.getByRole("button", { name: "创建项目" }));
  expect(await screen.findByRole("button", { name: "新项目" })).toBeInTheDocument();
  expect(await screen.findByText("a.txt")).toBeInTheDocument();

  await userEvent.click(screen.getByRole("button", { name: "删除文件 a.txt" }));
  await waitFor(() => expect(screen.queryByText("a.txt")).toBeNull());
  expect(deleteProjectFile).toHaveBeenCalledWith("p2", "f2");
});
