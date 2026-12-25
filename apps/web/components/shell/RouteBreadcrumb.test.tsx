// @vitest-environment jsdom

import { render, screen, waitFor } from "@testing-library/react";
import { beforeEach, expect, test, vi } from "vitest";

vi.mock("next/navigation", () => ({ usePathname: () => "/" }));
vi.mock("next/link", () => ({
  default: ({ href, children, ...rest }: { href: string; children: React.ReactNode }) => (
    <a href={href} {...rest}>{children}</a>
  ),
}));
vi.mock("@/lib/api", () => ({ getTask: vi.fn() }));

import { RouteBreadcrumb } from "./RouteBreadcrumb";

beforeEach(() => {
  localStorage.clear();
});

test("simple mode uses simple breadcrumb labels and hides admin shortcuts", async () => {
  render(<RouteBreadcrumb />);
  expect(await screen.findByText("工作台")).toBeInTheDocument();
  expect(screen.getByText("新建任务")).toBeInTheDocument();
  expect(screen.queryByRole("link", { name: "计费" })).toBeNull();
  expect(screen.queryByRole("link", { name: "网关状态" })).toBeNull();
});

test("advanced mode keeps billing/gateway shortcuts and original labels", async () => {
  localStorage.setItem("opentalos.uiMode", "advanced");
  render(<RouteBreadcrumb />);
  await waitFor(() => expect(screen.getByText("新对话")).toBeInTheDocument());
  expect(screen.getByRole("link", { name: "计费" })).toBeInTheDocument();
  expect(screen.getByRole("link", { name: "网关状态" })).toBeInTheDocument();
});
