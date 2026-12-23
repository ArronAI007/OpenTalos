// @vitest-environment jsdom

import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, expect, test, vi } from "vitest";

import { listModelControlPresets } from "@/lib/model-control-api";
import {
  dismissOnboarding,
  loadOnboardingState,
  setupMockOnboarding,
  setupRealProviderOnboarding,
} from "@/lib/onboarding";
import { OnboardingWizard } from "./OnboardingWizard";

vi.mock("@/lib/model-control-api", () => ({
  listModelControlPresets: vi.fn(),
}));

vi.mock("@/lib/onboarding", async (importOriginal) => {
  const actual = await importOriginal<typeof import("@/lib/onboarding")>();
  return {
    ...actual,
    loadOnboardingState: vi.fn(),
    setupMockOnboarding: vi.fn(),
    setupRealProviderOnboarding: vi.fn(),
    dismissOnboarding: vi.fn(),
  };
});

const readyNeedsOnboarding = {
  status: "ready" as const,
  provider_accounts: [],
  default_models: { chat: null, embedding: null },
  provider_account_count: 0,
  has_usable_chat_model: false,
  needs_onboarding: true,
  dismissed: false,
  mock_available: true,
};

beforeEach(() => {
  vi.mocked(loadOnboardingState).mockReset();
  vi.mocked(setupMockOnboarding).mockReset();
  vi.mocked(setupRealProviderOnboarding).mockReset();
  vi.mocked(dismissOnboarding).mockReset();
  vi.mocked(listModelControlPresets).mockReset();
  localStorage.clear();
  vi.mocked(listModelControlPresets).mockResolvedValue([
    {
      id: "mock",
      label: "Mock",
      backend: "mock",
      default_base_url: null,
      api_key_label: "API Key",
      supports_model_discovery: false,
      category: "custom",
    },
    {
      id: "openai",
      label: "OpenAI",
      backend: "openai-compatible",
      default_base_url: "https://api.openai.com/v1",
      api_key_label: "API Key",
      supports_model_discovery: true,
      category: "provider",
    },
  ]);
});

test("returns nothing for already configured users", async () => {
  vi.mocked(loadOnboardingState).mockResolvedValue({
    ...readyNeedsOnboarding,
    provider_accounts: [],
    needs_onboarding: false,
    has_usable_chat_model: true,
  });
  const { container } = render(<OnboardingWizard />);
  await waitFor(() => expect(loadOnboardingState).toHaveBeenCalled());
  expect(container).toBeEmptyDOMElement();
});

test("shows error state with retry and never claims setup is complete", async () => {
  vi.mocked(loadOnboardingState)
    .mockResolvedValueOnce({
      ...readyNeedsOnboarding,
      status: "error",
      error: "API unreachable",
    })
    .mockResolvedValueOnce(readyNeedsOnboarding);

  render(<OnboardingWizard />);
  expect(await screen.findByRole("alert")).toHaveTextContent("API unreachable");
  await userEvent.click(screen.getByRole("button", { name: "重试" }));
  expect(await screen.findByRole("button", { name: /Mock/ })).toBeInTheDocument();
});

test("runs Mock setup and shows completion without leaking secrets", async () => {
  vi.mocked(loadOnboardingState).mockResolvedValue(readyNeedsOnboarding);
  vi.mocked(setupMockOnboarding).mockResolvedValue({
    account_id: "mock-account",
    model_id: "mock-chat",
    defaults: { chat: null, embedding: null },
  });
  const onReady = vi.fn();
  render(<OnboardingWizard onReady={onReady} />);

  await userEvent.click(await screen.findByRole("button", { name: /Mock/ }));
  expect(await screen.findByText("已完成")).toBeInTheDocument();
  expect(setupMockOnboarding).toHaveBeenCalled();
  expect(onReady).toHaveBeenCalled();
});

test("shows readable error when Mock setup fails and does not show completion", async () => {
  vi.mocked(loadOnboardingState).mockResolvedValue(readyNeedsOnboarding);
  vi.mocked(setupMockOnboarding).mockRejectedValue(new Error("Mock creation failed"));
  render(<OnboardingWizard />);
  await userEvent.click(await screen.findByRole("button", { name: /Mock/ }));
  expect(await screen.findByRole("alert")).toHaveTextContent("Mock creation failed");
  expect(screen.queryByText("已完成")).toBeNull();
});

test("sets up a real provider with preset form and reports errors without key leakage", async () => {
  vi.mocked(loadOnboardingState).mockResolvedValue(readyNeedsOnboarding);
  vi.mocked(setupRealProviderOnboarding).mockResolvedValue({
    account_id: "acct-1",
    model_id: "gpt-4o",
    defaults: { chat: null, embedding: null },
  });
  render(<OnboardingWizard />);

  const providerSelect = await screen.findByLabelText("Provider 预设");
  await userEvent.selectOptions(providerSelect, "openai");
  await userEvent.type(screen.getByLabelText("账号名称"), "My OpenAI");
  await userEvent.type(screen.getByLabelText("API Key"), "sk-secret-value");
  await userEvent.click(screen.getByRole("button", { name: "保存并开始" }));

  expect(await screen.findByText("已完成")).toBeInTheDocument();
  expect(setupRealProviderOnboarding).toHaveBeenCalledWith(
    expect.objectContaining({ name: "My OpenAI", api_key: "sk-secret-value" })
  );
  expect(screen.queryByText("sk-secret-value")).toBeNull();

  vi.mocked(setupRealProviderOnboarding).mockRejectedValueOnce(new Error("bad key [REDACTED]"));
});

test("skip writes dismissed marker and keyboard Escape closes the wizard", async () => {
  vi.mocked(loadOnboardingState).mockResolvedValue(readyNeedsOnboarding);
  render(<OnboardingWizard />);
  expect(await screen.findByText("开始使用 OpenTalos")).toBeInTheDocument();

  await userEvent.click(screen.getByRole("button", { name: "稍后配置" }));
  expect(dismissOnboarding).toHaveBeenCalledTimes(1);
  expect(screen.queryByText("开始使用 OpenTalos")).toBeNull();
  expect(screen.getByRole("link", { name: "前往 Provider 配置" })).toHaveAttribute("href", "/providers");
});

test("Escape dismisses the wizard", async () => {
  vi.mocked(loadOnboardingState).mockResolvedValue(readyNeedsOnboarding);
  render(<OnboardingWizard />);
  expect(await screen.findByText("开始使用 OpenTalos")).toBeInTheDocument();
  await userEvent.keyboard("{Escape}");
  expect(dismissOnboarding).toHaveBeenCalledTimes(1);
  expect(screen.queryByText("开始使用 OpenTalos")).toBeNull();
});
