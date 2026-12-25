// @vitest-environment jsdom

import { Suspense } from "react";
import { act, cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, test, vi } from "vitest";

vi.mock("next/navigation", () => ({
  usePathname: () => "/t/task-1",
  useRouter: () => ({ replace: vi.fn(), push: vi.fn() }),
}));
const mocks = vi.hoisted(() => ({ send: vi.fn() }));
vi.mock("@/lib/use-chat", () => ({
  useChat: () => ({
    messages: [],
    busy: false,
    send: mocks.send,
    stop: vi.fn(),
    deleteTurn: vi.fn(),
    respondToApproval: vi.fn(),
    regenerate: vi.fn(),
  }),
}));
vi.mock("@/lib/use-model-config", () => ({
  MODEL_REQUIRED_MESSAGE: "模型未配置",
  useModelConfig: () => ({
    status: "configured",
    ensureConfigured: vi.fn().mockResolvedValue(true),
  }),
}));
vi.mock("@/lib/api", () => ({
  getTask: vi.fn().mockResolvedValue({
    id: "task-1",
    title: "t",
    agent_id: null,
    agent_name: null,
  }),
  listCustomAgents: vi.fn().mockResolvedValue([]),
  listTaskAttachments: vi.fn().mockResolvedValue([]),
  listProjectFiles: vi.fn().mockResolvedValue([]),
  getProjectFile: vi.fn(),
  searchKnowledge: vi.fn().mockResolvedValue([]),
  uploadTaskAttachments: vi.fn().mockResolvedValue([]),
  updateTask: vi.fn(),
}));
vi.mock("@/lib/pending-message", () => ({
  takePendingMessage: () => null,
  stashPendingMessage: vi.fn(),
}));
vi.mock("@/components/chat/MessageList", () => ({
  MessageList: () => <div data-testid="message-list" />,
}));
vi.mock("@/components/chat/AgentTrace", () => ({
  AgentTrace: () => <div data-testid="agent-trace" />,
}));
vi.mock("@/components/chat/Composer", () => ({
  Composer: ({ onSend }: { onSend: (text: string) => void }) => (
    <button type="button" data-testid="composer-send" onClick={() => onSend("部署流程")}>
      send
    </button>
  ),
}));
vi.mock("@/components/chat/ModelConfigNotice", () => ({
  ModelConfigNotice: () => <div data-testid="model-notice" />,
}));
vi.mock("@/components/sessions/SessionMonitor", () => ({
  SessionMonitor: () => <div data-testid="session-monitor" />,
}));

import { getProjectFile, getTask, listProjectFiles, searchKnowledge } from "@/lib/api";
import TaskPage from "./page";

async function renderPage() {
  // `use(params)` suspends once; the act scope has to be awaited so React can
  // resume with the resolved params promise.
  await act(async () => {
    render(
      <Suspense fallback={<div>loading</div>}>
        <TaskPage params={Promise.resolve({ taskId: "task-1" })} />
      </Suspense>
    );
  });
}

beforeEach(() => {
  window.history.replaceState({}, "", "/t/task-1");
});

afterEach(() => {
  cleanup();
  window.history.replaceState({}, "", "/");
});

describe("task project files", () => {
  test("lists project files and references one into the current message", async () => {
    vi.mocked(getTask).mockResolvedValueOnce({
      id: "task-1",
      title: "t",
      agent_id: null,
      agent_name: null,
      project_id: "p1",
    } as never);
    vi.mocked(listProjectFiles).mockResolvedValueOnce([
      { id: "f1", project_id: "p1", name: "spec.md", mime_type: "text/markdown", size: 5, created_at: "" },
    ]);
    vi.mocked(getProjectFile).mockResolvedValueOnce({
      id: "f1", project_id: "p1", name: "spec.md", mime_type: "text/markdown", size: 5, created_at: "", content: "# spec",
    });
    await renderPage();
    const fileButton = await screen.findByRole("button", { name: "+ spec.md" });
    fireEvent.click(fileButton);
    await waitFor(() => expect(getProjectFile).toHaveBeenCalledWith("p1", "f1"));
  });
});

describe("task knowledge retrieval", () => {
  test("retrieves local knowledge and injects context with citations", async () => {
    vi.mocked(searchKnowledge).mockResolvedValueOnce([
      {
        id: "c1", source_type: "project_file", source_id: "f1", name: "guide.md",
        content: "部署流程说明", chunk_index: 0, project_id: "p1", task_id: null, score: 0.9,
      },
    ]);
    mocks.send.mockClear();
    await renderPage();
    fireEvent.click(await screen.findByTestId("composer-send"));
    expect(await screen.findByText(/知识库引用：/)).toBeInTheDocument();
    expect(screen.getByText(/guide.md/)).toBeInTheDocument();
    await waitFor(() => expect(searchKnowledge).toHaveBeenCalledWith("部署流程", { taskId: "task-1", projectId: null }));
    expect(mocks.send).toHaveBeenCalled();
    const sent = mocks.send.mock.calls.at(-1)?.[0] as string;
    expect(sent).toContain("<!-- opentalos-knowledge -->");
    expect(sent).toContain("guide.md");
  });
});

describe("task conversation tabs", () => {
  test("chat tab shows messages without the session panel", async () => {
    await renderPage();
    expect(await screen.findByTestId("message-list")).toBeInTheDocument();
    expect(screen.queryByTestId("session-monitor")).toBeNull();
    expect(screen.queryByTestId("agent-trace")).toBeNull();
  });

  test("trace tab merges the session panel into the trace view", async () => {
    window.history.replaceState({}, "", "/t/task-1?tab=trace");
    await renderPage();
    expect(await screen.findByTestId("agent-trace")).toBeInTheDocument();
    expect(screen.getByTestId("session-monitor")).toBeInTheDocument();
    expect(screen.queryByTestId("message-list")).toBeNull();
  });

  test("switching to 轨迹 moves the session panel over with the trace", async () => {
    await renderPage();
    expect(await screen.findByTestId("message-list")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("tab", { name: "轨迹" }));
    expect(await screen.findByTestId("agent-trace")).toBeInTheDocument();
    expect(screen.getByTestId("session-monitor")).toBeInTheDocument();
    expect(screen.queryByTestId("message-list")).toBeNull();
  });
});
