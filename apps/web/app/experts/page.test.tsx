// @vitest-environment jsdom

import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, test, vi } from "vitest";

const replace = vi.fn();
let currentTab = "skills";

vi.mock("next/navigation", () => ({
  useRouter: () => ({ replace }),
  useSearchParams: () => new URLSearchParams(`tab=${currentTab}`),
}));
vi.mock("@/app/agents/page", () => ({
  default: () => <div data-testid="agents-panel">agents panel</div>,
}));
vi.mock("@/app/skills/page", () => ({
  default: () => <div data-testid="skills-panel">skills panel</div>,
}));
vi.mock("@/app/mcp/page", () => ({
  default: () => <div data-testid="connectors-panel">connectors panel</div>,
}));

import ExpertsPage from "./page";

beforeEach(() => {
  replace.mockClear();
  currentTab = "skills";
});

describe("专家·技能·连接器 hub", () => {
  test("shows skills tab from ?tab=skills", () => {
    render(<ExpertsPage />);
    expect(screen.getByTestId("skills-panel")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "技能" })).toHaveAttribute("aria-pressed", "true");
  });

  test("switches between experts, skills, and connectors", async () => {
    currentTab = "agents";
    const { rerender } = render(<ExpertsPage />);
    expect(screen.getByTestId("agents-panel")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "连接器" }));
    expect(replace).toHaveBeenCalledWith("/experts?tab=connectors", { scroll: false });

    currentTab = "connectors";
    rerender(<ExpertsPage />);
    expect(screen.getByTestId("connectors-panel")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "技能" }));
    expect(replace).toHaveBeenCalledWith("/experts?tab=skills", { scroll: false });
  });
});
