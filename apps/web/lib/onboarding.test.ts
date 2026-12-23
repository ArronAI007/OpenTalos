// @vitest-environment jsdom

import { beforeEach, describe, expect, test, vi } from "vitest";

import {
  ONBOARDING_DISMISSED_KEY,
  MOCK_MODEL_ID,
  deriveOnboardingState,
  dismissOnboarding,
  loadOnboardingState,
  readOnboardingDismissed,
  setupMockOnboarding,
  setupRealProviderOnboarding,
} from "./onboarding";
import {
  addControlPlaneModel,
  createProviderAccount,
  discoverProviderModels,
  listControlPlaneModels,
  listDefaultModels,
  listProviderAccounts,
  setDefaultModel,
} from "@/lib/model-control-api";

vi.mock("@/lib/model-control-api", () => ({
  createProviderAccount: vi.fn(),
  addControlPlaneModel: vi.fn(),
  discoverProviderModels: vi.fn(),
  listControlPlaneModels: vi.fn(),
  listProviderAccounts: vi.fn(),
  listDefaultModels: vi.fn(),
  setDefaultModel: vi.fn(),
}));

const account = {
  id: "acct-1",
  created_at: "",
  updated_at: "",
  provider: "openai",
  name: "OpenAI",
  backend: "openai-compatible" as const,
  base_url: null,
  api_key_masked: "sk-***",
  proxy_url: null,
  enabled: true,
  model_count: 1,
};

const chatDefault = {
  account_id: "acct-1",
  provider: "openai",
  account_name: "OpenAI",
  backend: "openai-compatible",
  base_url: null,
  proxy_url: null,
  model_id: "gpt-4o",
  display_name: "GPT-4o",
  protocol: "openai-chat",
  purpose: "chat" as const,
  selection: "manual" as const,
};

beforeEach(() => {
  vi.mocked(createProviderAccount).mockReset();
  vi.mocked(addControlPlaneModel).mockReset();
  vi.mocked(discoverProviderModels).mockReset();
  vi.mocked(listControlPlaneModels).mockReset();
  vi.mocked(listProviderAccounts).mockReset();
  vi.mocked(listDefaultModels).mockReset();
  vi.mocked(setDefaultModel).mockReset();
  localStorage.clear();
});

describe("onboarding state derivation", () => {
  test("needs onboarding when there are no accounts or default models", () => {
    const state = deriveOnboardingState([], { chat: null, embedding: null }, false);
    expect(state.provider_account_count).toBe(0);
    expect(state.has_usable_chat_model).toBe(false);
    expect(state.needs_onboarding).toBe(true);
    expect(state.mock_available).toBe(true);
    expect(state.dismissed).toBe(false);
  });

  test("does not need onboarding with an enabled account and usable chat default", () => {
    const state = deriveOnboardingState([account], { chat: chatDefault, embedding: null }, false);
    expect(state.provider_account_count).toBe(1);
    expect(state.has_usable_chat_model).toBe(true);
    expect(state.needs_onboarding).toBe(false);
  });

  test("still needs onboarding when default chat points to embedding or a disabled account", () => {
    const embeddingDefault = { ...chatDefault, purpose: "embedding" as const };
    expect(deriveOnboardingState([account], { chat: embeddingDefault, embedding: null }).needs_onboarding).toBe(true);
    const disabled = { ...account, enabled: false };
    expect(deriveOnboardingState([disabled], { chat: chatDefault, embedding: null }).needs_onboarding).toBe(true);
    const missingAccount = { ...chatDefault, account_id: "missing" };
    expect(deriveOnboardingState([account], { chat: missingAccount, embedding: null }).needs_onboarding).toBe(true);
  });

  test("reads and writes the dismissed marker in localStorage", () => {
    expect(readOnboardingDismissed()).toBe(false);
    dismissOnboarding();
    expect(localStorage.getItem(ONBOARDING_DISMISSED_KEY)).toBe("1");
    expect(readOnboardingDismissed()).toBe(true);
  });
});

describe("loadOnboardingState", () => {
  test("loads accounts/defaults and returns ready state", async () => {
    vi.mocked(listProviderAccounts).mockResolvedValue([account]);
    vi.mocked(listDefaultModels).mockResolvedValue({ chat: chatDefault, embedding: null });
    const state = await loadOnboardingState();
    expect(state.status).toBe("ready");
    expect(state.needs_onboarding).toBe(false);
    expect(state.provider_accounts).toHaveLength(1);
  });

  test("returns an error state instead of claiming onboarding is unnecessary", async () => {
    vi.mocked(listProviderAccounts).mockRejectedValue(new Error("API down"));
    vi.mocked(listDefaultModels).mockResolvedValue({ chat: null, embedding: null });
    const state = await loadOnboardingState();
    expect(state.status).toBe("error");
    expect(state.error).toContain("API down");
    expect(state.needs_onboarding).toBe(true);
  });
});

describe("setupMockOnboarding", () => {
  test("creates mock account, adds model and sets default chat in sequence", async () => {
    vi.mocked(listProviderAccounts).mockResolvedValue([]);
    vi.mocked(createProviderAccount).mockResolvedValue({
      ...account,
      id: "mock-account",
      provider: "mock",
      name: "Mock",
      backend: "mock",
    });
    vi.mocked(listControlPlaneModels).mockResolvedValue([]);
    vi.mocked(addControlPlaneModel).mockResolvedValue({} as never);
    const defaults = { chat: { ...chatDefault, account_id: "mock-account", model_id: MOCK_MODEL_ID }, embedding: null };
    vi.mocked(setDefaultModel).mockResolvedValue(defaults);

    const result = await setupMockOnboarding();
    expect(createProviderAccount).toHaveBeenCalledWith(
      expect.objectContaining({ provider: "mock", backend: "mock", name: "Mock" })
    );
    expect(addControlPlaneModel).toHaveBeenCalledWith("mock-account", {
      model_id: MOCK_MODEL_ID,
      display_name: "Mock Chat",
      purpose: "chat",
    });
    expect(setDefaultModel).toHaveBeenCalledWith("chat", "mock-account", MOCK_MODEL_ID);
    expect(result.account_id).toBe("mock-account");
    expect(result.model_id).toBe(MOCK_MODEL_ID);
  });

  test("reuses existing mock account/model instead of duplicating", async () => {
    const mockAccount = { ...account, id: "mock-existing", provider: "mock", name: "Mock", backend: "mock" as const };
    vi.mocked(listProviderAccounts).mockResolvedValue([mockAccount]);
    vi.mocked(listControlPlaneModels).mockResolvedValue([
      { id: "m1", account_id: "mock-existing", model_id: MOCK_MODEL_ID, purpose: "chat" } as never,
    ]);
    vi.mocked(setDefaultModel).mockResolvedValue({ chat: chatDefault, embedding: null });

    await setupMockOnboarding();
    expect(createProviderAccount).not.toHaveBeenCalled();
    expect(addControlPlaneModel).not.toHaveBeenCalled();
    expect(setDefaultModel).toHaveBeenCalledWith("chat", "mock-existing", MOCK_MODEL_ID);
  });

  test("fails with readable error when account creation fails", async () => {
    vi.mocked(listProviderAccounts).mockResolvedValue([]);
    vi.mocked(createProviderAccount).mockRejectedValue(new Error("API 400 invalid account"));
    await expect(setupMockOnboarding()).rejects.toThrow("API 400 invalid account");
    expect(setDefaultModel).not.toHaveBeenCalled();
  });
});

describe("setupRealProviderOnboarding", () => {
  const preset = {
    id: "openai",
    label: "OpenAI",
    backend: "openai-compatible" as const,
    default_base_url: "https://api.openai.com/v1",
    api_key_label: "API Key",
    supports_model_discovery: true,
    category: "provider" as const,
  };

  test("creates account, discovers models, and sets default chat model", async () => {
    vi.mocked(createProviderAccount).mockResolvedValue({ ...account, id: "new-acct" });
    vi.mocked(discoverProviderModels).mockResolvedValue([
      { id: "row-1", account_id: "new-acct", model_id: "gpt-4o-mini", purpose: "chat" } as never,
    ]);
    vi.mocked(setDefaultModel).mockResolvedValue({ chat: chatDefault, embedding: null });

    const result = await setupRealProviderOnboarding({
      preset,
      name: "My OpenAI",
      api_key: "sk-secret-value",
      base_url: "https://api.openai.com/v1",
    });
    expect(createProviderAccount).toHaveBeenCalledWith(
      expect.objectContaining({
        provider: "openai",
        name: "My OpenAI",
        backend: "openai-compatible",
        api_key: "sk-secret-value",
      })
    );
    expect(discoverProviderModels).toHaveBeenCalledWith("new-acct");
    expect(setDefaultModel).toHaveBeenCalledWith("chat", "new-acct", "gpt-4o-mini");
    expect(result.model_id).toBe("gpt-4o-mini");
  });

  test("falls back to manual model id when discovery fails and never leaks api key in errors", async () => {
    vi.mocked(createProviderAccount).mockResolvedValue({ ...account, id: "new-acct" });
    vi.mocked(discoverProviderModels).mockRejectedValue(new Error("discovery failed"));
    vi.mocked(addControlPlaneModel).mockResolvedValue({} as never);
    vi.mocked(setDefaultModel).mockResolvedValue({ chat: chatDefault, embedding: null });

    await setupRealProviderOnboarding({
      preset,
      name: "My OpenAI",
      api_key: "sk-secret-value",
      base_url: "https://api.openai.com/v1",
      model_id: "custom-model",
    });
    expect(addControlPlaneModel).toHaveBeenCalledWith("new-acct", {
      model_id: "custom-model",
      purpose: "chat",
    });
    expect(setDefaultModel).toHaveBeenCalledWith("chat", "new-acct", "custom-model");

    vi.mocked(createProviderAccount).mockRejectedValue(new Error("bad key sk-secret-value"));
    await expect(
      setupRealProviderOnboarding({
        preset,
        name: "My OpenAI",
        api_key: "sk-secret-value",
        base_url: "https://api.openai.com/v1",
        model_id: "custom-model",
      })
    ).rejects.toThrow("bad key [REDACTED]");
  });
});
