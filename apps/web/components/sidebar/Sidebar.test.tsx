// @vitest-environment jsdom

import { render, screen } from "@testing-library/react";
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

test("unified sidebar lists every workbench and observability destination", async () => {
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
  expect(screen.getByRole("link", { name: "专家·技能·连接器" })).toHaveAttribute("href", "/experts");
  expect(screen.getByRole("link", { name: "知识库" })).toHaveAttribute("href", "/knowledge");
  expect(screen.getByRole("link", { name: "项目与文件" })).toHaveAttribute("href", "/projects");
  expect(screen.getByRole("link", { name: "深度研究" })).toHaveAttribute("href", "/deepresearch");
  expect(screen.getByRole("link", { name: "历史会话" })).toHaveAttribute("href", "/conversations");
  expect(screen.getByRole("link", { name: "资源库" })).toHaveAttribute("href", "/resources");
  expect(screen.getByRole("link", { name: "模型与供应商" })).toHaveAttribute("href", "/providers");
  expect(screen.getByRole("link", { name: "本地网关" })).toHaveAttribute("href", "/gateway");
  expect(screen.getByRole("link", { name: "路由" })).toHaveAttribute("href", "/routing");
  expect(screen.getByRole("link", { name: "用量与成本" })).toHaveAttribute("href", "/usage");
  expect(screen.getByRole("link", { name: "评估中心" })).toHaveAttribute("href", "/eval");
  expect(screen.queryByRole("link", { name: "计费" })).toBeNull();
  expect(screen.queryByRole("button", { name: "简单模式" })).toBeNull();
  expect(screen.queryByRole("button", { name: "高级模式" })).toBeNull();
  expect(screen.getByText("本地优先")).toBeInTheDocument();
});
