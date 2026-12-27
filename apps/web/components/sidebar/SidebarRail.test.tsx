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

test("simple rail only exposes simple workbench destinations", () => {
  const { rerender } = render(<SidebarRail onExpand={() => {}} onOpenSearch={() => {}} uiMode="simple" />);
  expect(screen.getByRole("link", { name: "新建任务" })).toHaveAttribute("href", "/");
  expect(screen.getByRole("link", { name: "助理" })).toHaveAttribute("href", "/agents");
  expect(screen.getByRole("link", { name: "历史会话" })).toHaveAttribute("href", "/conversations");
  expect(screen.getByRole("link", { name: "深度研究" })).toHaveAttribute("href", "/deepresearch");
  expect(screen.getByRole("link", { name: "专家·技能·连接器" })).toHaveAttribute("href", "/skills");
  expect(screen.getByRole("link", { name: "项目与文件" })).toHaveAttribute("href", "/projects");
  expect(screen.queryByRole("link", { name: "Agent" })).toBeNull();
  expect(screen.queryByRole("link", { name: "计费" })).toBeNull();

  rerender(<SidebarRail onExpand={() => {}} onOpenSearch={() => {}} uiMode="advanced" />);
  expect(screen.getByRole("link", { name: "Agent" })).toBeInTheDocument();
  expect(screen.getByRole("link", { name: "计费" })).toBeInTheDocument();
});
