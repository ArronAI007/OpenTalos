import { describe, expect, test, vi } from "vitest";

import { listTasks } from "./api";
import type { Task } from "./api";
import {
  getTasksSnapshot,
  loadTasks,
  removeTask,
  replaceTasks,
  subscribeTasks,
  updateTask,
} from "./task-store";

vi.mock("./api", () => ({ listTasks: vi.fn() }));

function task(id: string, title: string): Task {
  return {
    id,
    title,
    agent_type: "react",
    updated_at: "2026-12-09T12:00:00",
    pinned: false,
    starred: false,
    archived: false,
    project_id: null,
  };
}

describe("task store", () => {
  test("loads once, notifies subscribers and applies local mutations", async () => {
    replaceTasks([]);
    const listener = vi.fn();
    const unsubscribe = subscribeTasks(listener);
    vi.mocked(listTasks).mockResolvedValue([task("1", "one")]);

    await loadTasks(true);
    expect(getTasksSnapshot()?.map((item) => item.title)).toEqual(["one"]);
    expect(listener).toHaveBeenCalled();

    updateTask(task("1", "renamed"));
    expect(getTasksSnapshot()?.[0].title).toBe("renamed");
    removeTask("1");
    expect(getTasksSnapshot()).toEqual([]);
    unsubscribe();
  });
});
