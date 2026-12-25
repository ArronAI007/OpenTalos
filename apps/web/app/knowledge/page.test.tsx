// @vitest-environment jsdom

import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, expect, test, vi } from "vitest";

import {
  listKnowledgeSources,
  listProjects,
  listTasks,
  reindexKnowledge,
  searchKnowledgeDetailed,
} from "@/lib/api";
import KnowledgePage from "./page";

vi.mock("@/lib/api", () => ({
  listKnowledgeSources: vi.fn(),
  listProjects: vi.fn(),
  listTasks: vi.fn(),
  reindexKnowledge: vi.fn(),
  searchKnowledgeDetailed: vi.fn(),
}));

beforeEach(() => {
  vi.mocked(listKnowledgeSources).mockReset();
  vi.mocked(listProjects).mockReset();
  vi.mocked(listTasks).mockReset();
  vi.mocked(reindexKnowledge).mockReset();
  vi.mocked(searchKnowledgeDetailed).mockReset();
  vi.mocked(listKnowledgeSources).mockResolvedValue({
    sources: [
      {
        source_type: "project_file",
        source_id: "f1",
        name: "guide.md",
        project_id: "p1",
        task_id: null,
        chunk_count: 2,
        indexed_at: "2026-01-01",
      },
    ],
    total_sources: 1,
    total_chunks: 2,
  });
  vi.mocked(listProjects).mockResolvedValue([{ id: "p1", name: "Demo Project", created_at: "" }]);
  vi.mocked(listTasks).mockResolvedValue([
    {
      id: "t1",
      title: "Research task",
      agent_type: "react",
      updated_at: "",
      pinned: false,
      starred: false,
      archived: false,
      project_id: "p1",
    },
  ]);
});

test("lists indexed sources and rebuilds the local index", async () => {
  vi.mocked(reindexKnowledge).mockResolvedValue({
    sources: [
      {
        source_type: "task_attachment",
        source_id: "a1",
        name: "notes.txt",
        project_id: null,
        task_id: "t1",
        chunk_count: 1,
        indexed_at: "2026-01-02",
      },
    ],
    total_sources: 1,
    total_chunks: 1,
    indexed_chunks: 1,
  });
  render(<KnowledgePage />);
  expect(await screen.findByText("guide.md")).toBeInTheDocument();
  expect(screen.getByText(/1 个来源/)).toBeInTheDocument();
  await userEvent.click(screen.getByRole("button", { name: "重建索引" }));
  await waitFor(() => expect(reindexKnowledge).toHaveBeenCalledTimes(1));
  expect(await screen.findByText("notes.txt")).toBeInTheDocument();
  expect(await screen.findByText(/索引已重建/)).toBeInTheDocument();
});

test("tests retrieval with project scope and shows chunks", async () => {
  vi.mocked(searchKnowledgeDetailed).mockResolvedValue({
    retrieval: "hybrid",
    chunks: [
      {
        id: "c1",
        source_type: "project_file",
        source_id: "f1",
        name: "guide.md",
        content: "部署流程说明",
        chunk_index: 0,
        project_id: "p1",
        task_id: null,
        score: 0.9,
      },
    ],
  });
  render(<KnowledgePage />);
  await screen.findByText("guide.md");
  await userEvent.click(screen.getByRole("button", { name: "按项目" }));
  await screen.findByLabelText("选择检索项目");
  await userEvent.type(screen.getByLabelText("检索关键词"), "部署流程");
  await userEvent.click(screen.getByRole("button", { name: "测试检索" }));
  await waitFor(() =>
    expect(searchKnowledgeDetailed).toHaveBeenCalledWith("部署流程", {
      projectId: "p1",
      taskId: undefined,
      limit: 5,
    }),
  );
  expect(await screen.findByText("部署流程说明")).toBeInTheDocument();
  expect(screen.getByText(/score 0.90/)).toBeInTheDocument();
  expect(screen.getByText(/混合检索/)).toBeInTheDocument();
});
