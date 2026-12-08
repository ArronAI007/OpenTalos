// @vitest-environment jsdom

import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, expect, test, vi } from "vitest";

import { listAgentCatalog } from "@/lib/agent-platform-api";
import { listProviderAccounts, listRoutingGroups } from "@/lib/model-control-api";
import { AgentQuickStart } from "./AgentQuickStart";

vi.mock("@/lib/agent-platform-api", () => ({
  listAgentCatalog: vi.fn(),
}));

vi.mock("@/lib/model-control-api", () => ({
  listProviderAccounts: vi.fn(),
  listRoutingGroups: vi.fn(),
}));

beforeEach(() => {
  vi.mocked(listProviderAccounts).mockReset();
  vi.mocked(listAgentCatalog).mockReset();
  vi.mocked(listRoutingGroups).mockReset();
});

test("quick start links to providers and exposes installed agent selection", async () => {
  vi.mocked(listProviderAccounts).mockResolvedValue([
    { id: "provider-1", enabled: true },
  ] as never);
  vi.mocked(listAgentCatalog).mockResolvedValue([
    { id: "codex", name: "Codex", installed: true },
    { id: "pi", name: "Pi", installed: true },
  ] as never);
  vi.mocked(listRoutingGroups).mockResolvedValue([]);
  const onSelectAgent = vi.fn();
  localStorage.setItem("opentalos.quickstart.touched", "1");

  render(<AgentQuickStart onSelectAgent={onSelectAgent} />);

  expect(await screen.findByText("已完成 2/3")).toBeInTheDocument();
  expect(screen.getByText("已发现 2 个本地 Agent。")).toBeInTheDocument();
  expect(screen.getByRole("link", { name: "管理供应商" })).toHaveAttribute(
    "href",
    "/providers"
  );
  expect(screen.getByRole("link", { name: "创建路由组" })).toHaveAttribute(
    "href",
    "/routing-groups"
  );

  await userEvent.click(screen.getByRole("button", { name: /Codex/ }));
  expect(onSelectAgent).toHaveBeenCalledWith("codex");
});
