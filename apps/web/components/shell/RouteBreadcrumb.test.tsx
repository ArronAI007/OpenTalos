// @vitest-environment jsdom

import { render, screen } from "@testing-library/react";
import { expect, test, vi } from "vitest";

vi.mock("next/navigation", () => ({ usePathname: () => "/" }));
vi.mock("next/link", () => ({
  default: ({ href, children, ...rest }: { href: string; children: React.ReactNode }) => (
    <a href={href} {...rest}>{children}</a>
  ),
}));
vi.mock("@/lib/api", () => ({ getTask: vi.fn() }));

import { RouteBreadcrumb } from "./RouteBreadcrumb";

test("renders the unified workbench breadcrumb and admin shortcuts", async () => {
  render(<RouteBreadcrumb />);
  expect(await screen.findByText("工作台")).toBeInTheDocument();
  expect(screen.getByText("新建任务")).toBeInTheDocument();
  expect(screen.getByRole("link", { name: "计费" })).toBeInTheDocument();
  expect(screen.getByRole("link", { name: "网关状态" })).toBeInTheDocument();
});
