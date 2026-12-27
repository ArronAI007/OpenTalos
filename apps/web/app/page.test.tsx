// @vitest-environment jsdom

import { render, screen } from "@testing-library/react";
import { afterEach, describe, expect, test, vi } from "vitest";

vi.mock("@/components/chat/HomeComposer", () => ({
  HomeComposer: () => <div data-testid="composer" />,
}));
vi.mock("@/components/chat/HomeRecent", () => ({
  HomeRecent: () => <div data-testid="recent" />,
}));
vi.mock("@/components/chat/HomeTrace", () => ({
  HomeTrace: () => <div data-testid="trace" />,
}));
vi.mock("@/components/onboarding/OnboardingWizard", () => ({
  OnboardingWizard: () => null,
}));

import Home from "./page";

afterEach(() => {
  window.history.replaceState({}, "", "/");
});

describe("new chat home", () => {
  test("does not show the conversation/trace tabs before a conversation exists", async () => {
    window.history.replaceState({}, "", "/");
    render(<Home />);

    expect(await screen.findByTestId("composer")).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "OpenTalos，我帮你" })).toBeInTheDocument();
    expect(screen.queryByRole("tab")).toBeNull();
    expect(screen.queryByRole("tablist")).toBeNull();
    expect(screen.queryByText("对话")).toBeNull();
    expect(screen.queryByText("轨迹")).toBeNull();
  });

  test("keeps the trace view reachable from /?tab=trace without the tabs", async () => {
    window.history.replaceState({}, "", "/?tab=trace");
    render(<Home />);

    expect(await screen.findByTestId("trace")).toBeInTheDocument();
    expect(screen.queryByRole("tab")).toBeNull();
    expect(screen.getByRole("link", { name: "返回新对话" })).toHaveAttribute(
      "href",
      "/"
    );
  });

  test("renders the trace view for the legacy /runs redirect target", async () => {
    window.history.replaceState({}, "", "/?tab=runs");
    render(<Home />);

    expect(await screen.findByTestId("trace")).toBeInTheDocument();
  });
});
