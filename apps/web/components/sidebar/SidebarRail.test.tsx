// @vitest-environment jsdom

import { render, screen } from "@testing-library/react";
import { expect, test, vi } from "vitest";

vi.mock("next/navigation", () => ({ usePathname: () => "/" }));
vi.mock("next/link", () => ({
  default: ({ href, children, ...rest }: { href: string; children: React.ReactNode }) => (
    <a href={href} {...rest}>
      {children}
    </a>
  ),
}));
vi.mock("@/components/ui/icons", async (importOriginal) => {
  const actual = await importOriginal<typeof import("@/components/ui/icons")>();
  return actual;
});

import { SidebarRail } from "./SidebarClient";

test("collapsed rail exposes the unified navigation destinations", () => {
  render(<SidebarRail onExpand={() => {}} onOpenSearch={() => {}} />);
  expect(screen.getByRole("link", { name: "新建任务" })).toHaveAttribute("href", "/");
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
  expect(screen.getByRole("link", { name: "设置" })).toHaveAttribute("href", "/settings");
});
