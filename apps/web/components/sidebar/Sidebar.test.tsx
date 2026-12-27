// @vitest-environment jsdom

import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, expect, test, vi } from "vitest";

vi.mock("next/navigation", () => ({ usePathname: () => "/" }));
vi.mock("next/link", () => ({
  default: ({ href, children, ...rest }: { href: string; children: React.ReactNode }) => (
    <a href={href} {...rest}>
      {children}
    </a>
  ),
}));
vi.mock("@/components/sidebar/SidebarClient", () => ({
  SidebarRail: () => null,
  TaskList: () => null,
}));
vi.mock("@/components/sidebar/SidebarHeader", () => ({ SidebarHeader: () => null }));
vi.mock("@/components/search/SearchModal", () => ({ SearchModal: () => null }));
vi.mock("@/components/settings/SettingsDialog", () => ({ SettingsDialog: () => null }));
vi.mock("@/components/ThemeToggle", () => ({ ThemeToggle: () => null }));
vi.mock("@/lib/use-localized-dom", () => ({ useLocalizedDom: () => undefined }));
vi.mock("@/lib/release-api", () => ({
  fetchReleaseInfo: () => Promise.resolve({ version: "1.0.0" }),
}));

import { Sidebar } from "./Sidebar";

beforeEach(() => {
  localStorage.clear();
});

test("simple mode hides developer/admin groups and can switch to advanced mode", async () => {
  render(
    <Sidebar
      collapsed={false}
      mobileOpen={false}
      onToggleCollapse={vi.fn()}
      onCloseMobile={vi.fn()}
    />
  );

  expect(await screen.findByRole("link", { name: "新建任务" })).toHaveAttribute("href", "/");
  expect(screen.getByRole("link", { name: "助理" })).toHaveAttribute("href", "/agents");
  expect(screen.getByRole("link", { name: "历史会话" })).toHaveAttribute("href", "/conversations");
  expect(screen.getByRole("link", { name: "专家·技能·连接器" })).toHaveAttribute("href", "/skills");
  expect(screen.getByRole("link", { name: "项目与文件" })).toHaveAttribute("href", "/projects");
  expect(screen.getByRole("link", { name: "知识库" })).toHaveAttribute("href", "/knowledge");
  expect(screen.getByRole("link", { name: "深度研究" })).toHaveAttribute("href", "/deepresearch");
  expect(screen.queryByRole("link", { name: "计费" })).toBeNull();
  expect(screen.queryByRole("link", { name: "Agent" })).toBeNull();
  expect(screen.queryByRole("link", { name: "评估中心" })).toBeNull();

  await userEvent.click(screen.getByRole("button", { name: "高级模式" }));
  expect(localStorage.getItem("opentalos.uiMode")).toBe("advanced");
  expect(screen.getByRole("link", { name: "新对话" })).toBeInTheDocument();
  expect(screen.getByRole("link", { name: "Agent" })).toBeInTheDocument();
  await userEvent.click(screen.getByRole("button", { name: /工作台与观测/ }));
  expect(screen.getByRole("link", { name: "计费" })).toBeInTheDocument();

  await userEvent.click(screen.getByRole("button", { name: "简单模式" }));
  expect(localStorage.getItem("opentalos.uiMode")).toBe("simple");
  expect(screen.queryByRole("link", { name: "计费" })).toBeNull();
});
