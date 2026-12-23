// @vitest-environment jsdom

import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, expect, test, vi } from "vitest";

import RoutingGroupsPage from "./page";
import { createRoutingGroup, listControlPlaneModels, listRoutingGroups } from "@/lib/model-control-api";

vi.mock("@/lib/model-control-api", async (importOriginal) => {
  const actual = await importOriginal<typeof import("@/lib/model-control-api")>();
  return {
    ...actual,
    listRoutingGroups: vi.fn(),
    listControlPlaneModels: vi.fn(),
    createRoutingGroup: vi.fn(),
    updateRoutingGroup: vi.fn(),
    deleteRoutingGroup: vi.fn(),
    addRoutingIntent: vi.fn(),
    deleteRoutingIntent: vi.fn(),
  };
});

beforeEach(() => {
  vi.clearAllMocks();
  vi.mocked(listRoutingGroups).mockResolvedValue([]);
  vi.mocked(listControlPlaneModels).mockResolvedValue([
    {
      id: "m1", account_id: "a1", provider: "openai", account_name: "Primary",
      model_id: "gpt-4o", display_name: "GPT-4o", protocol: "openai-chat",
      purpose: "chat", context_window: 128000, supports_tools: true,
      supports_thinking: false, source: "provider", fetched_at: "",
    },
    {
      id: "m2", account_id: "a1", provider: "openai", account_name: "Primary",
      model_id: "text-embedding-3-small", display_name: "Embedding",
      protocol: "openai-embedding", purpose: "embedding", context_window: null,
      supports_tools: false, supports_thinking: false, source: "provider", fetched_at: "",
    },
  ]);
  vi.mocked(createRoutingGroup).mockResolvedValue({
    id: "g1", name: "embed", mode: "order", sticky: true, preference: "none",
    purpose: "embedding", intent_model: null, created_at: "", updated_at: "",
    members: [], intents: [],
  });
});

test("routing page filters suggestions by purpose and submits embedding purpose", async () => {
  render(<RoutingGroupsPage />);
  await waitFor(() => expect(screen.getByLabelText("路由组用途")).toBeTruthy());
  expect(screen.getByText("openai/Primary/gpt-4o")).toBeTruthy();
  expect(screen.queryByText("openai/Primary/text-embedding-3-small")).toBeNull();
  await userEvent.selectOptions(screen.getByLabelText("路由组用途"), "embedding");
  expect(await screen.findByText("openai/Primary/text-embedding-3-small")).toBeTruthy();
  expect(screen.queryByText("openai/Primary/gpt-4o")).toBeNull();
  await userEvent.type(screen.getByPlaceholderText("路由组名称"), "embed");
  await userEvent.click(screen.getByText("openai/Primary/text-embedding-3-small"));
  await userEvent.click(screen.getByText("创建路由组"));
  await waitFor(() => expect(createRoutingGroup).toHaveBeenCalledWith(expect.objectContaining({
    name: "embed", purpose: "embedding",
    members: [{ target: "openai/Primary/text-embedding-3-small", weight: 1 }],
  })));
  expect(await screen.findByText("Embedding")).toBeTruthy();
});
