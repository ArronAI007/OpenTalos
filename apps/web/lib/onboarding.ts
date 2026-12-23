import {
  addControlPlaneModel,
  createProviderAccount,
  discoverProviderModels,
  listControlPlaneModels,
  listDefaultModels,
  listProviderAccounts,
  setDefaultModel,
  type DefaultModels,
  type ProviderAccount,
  type ProviderPreset,
} from "@/lib/model-control-api";

export const ONBOARDING_DISMISSED_KEY = "opentalos:onboarding:dismissed";
export const MOCK_ACCOUNT_NAME = "Mock";
export const MOCK_MODEL_ID = "mock-chat";

export interface OnboardingDerivedState {
  provider_accounts: ProviderAccount[];
  default_models: DefaultModels;
  provider_account_count: number;
  has_usable_chat_model: boolean;
  needs_onboarding: boolean;
  dismissed: boolean;
  mock_available: boolean;
}

export interface OnboardingState extends OnboardingDerivedState {
  status: "ready" | "error";
  error?: string;
}

export interface OnboardingResult {
  account_id: string;
  model_id: string;
  defaults: DefaultModels;
}

export interface RealProviderInput {
  preset: ProviderPreset;
  name: string;
  api_key: string;
  base_url?: string;
  model_id?: string;
}

function storage(): Storage | null {
  try {
    return typeof localStorage === "undefined" ? null : localStorage;
  } catch {
    return null;
  }
}

export function readOnboardingDismissed(): boolean {
  try {
    return storage()?.getItem(ONBOARDING_DISMISSED_KEY) === "1";
  } catch {
    return false;
  }
}

export function dismissOnboarding(): void {
  try {
    storage()?.setItem(ONBOARDING_DISMISSED_KEY, "1");
  } catch {
    // localStorage 不可用时仅跳过持久化，不阻塞后续配置
  }
}

export function deriveOnboardingState(
  accounts: ProviderAccount[],
  defaults: DefaultModels,
  dismissed = false
): OnboardingDerivedState {
  const defaultChat = defaults.chat;
  const matchedAccount = defaultChat
    ? accounts.find((item) => item.id === defaultChat.account_id && item.enabled)
    : undefined;
  const hasUsableChatModel = Boolean(
    defaultChat &&
      defaultChat.purpose !== "embedding" &&
      matchedAccount
  );
  const providerAccountCount = accounts.length;
  return {
    provider_accounts: accounts,
    default_models: defaults,
    provider_account_count: providerAccountCount,
    has_usable_chat_model: hasUsableChatModel,
    needs_onboarding: providerAccountCount === 0 || !hasUsableChatModel,
    dismissed,
    mock_available: true,
  };
}

export async function loadOnboardingState(): Promise<OnboardingState> {
  const dismissed = readOnboardingDismissed();
  try {
    const [accounts, defaults] = await Promise.all([
      listProviderAccounts(),
      listDefaultModels(),
    ]);
    return {
      status: "ready",
      ...deriveOnboardingState(accounts, defaults, dismissed),
    };
  } catch (error) {
    return {
      status: "error",
      provider_accounts: [],
      default_models: { chat: null, embedding: null },
      provider_account_count: 0,
      has_usable_chat_model: false,
      needs_onboarding: true,
      dismissed,
      mock_available: true,
      error: error instanceof Error ? error.message : "无法读取模型配置",
    };
  }
}

function sanitizeError(error: unknown, secret?: string): Error {
  const message = error instanceof Error ? error.message : String(error);
  if (!secret) return new Error(message);
  return new Error(message.split(secret).join("[REDACTED]"));
}

function isConflict(error: unknown): boolean {
  const message = error instanceof Error ? error.message : String(error);
  return /\b409\b|conflict|exist|already|已存在/i.test(message);
}

export async function setupMockOnboarding(): Promise<OnboardingResult> {
  const accounts = await listProviderAccounts();
  let account = accounts.find(
    (item) => item.provider === "mock" && item.enabled
  );
  if (!account) {
    try {
      account = await createProviderAccount({
        provider: "mock",
        name: MOCK_ACCOUNT_NAME,
        backend: "mock",
        api_key: "mock-key",
      });
    } catch (error) {
      throw sanitizeError(error, "mock-key");
    }
  }
  const models = await listControlPlaneModels(account.id);
  const hasModel = models.some((item) => item.model_id === MOCK_MODEL_ID);
  if (!hasModel) {
    try {
      await addControlPlaneModel(account.id, {
        model_id: MOCK_MODEL_ID,
        display_name: "Mock Chat",
        purpose: "chat",
      });
    } catch (error) {
      if (!isConflict(error)) throw sanitizeError(error, "mock-key");
    }
  }
  let defaults: DefaultModels;
  try {
    defaults = await setDefaultModel("chat", account.id, MOCK_MODEL_ID);
  } catch (error) {
    throw sanitizeError(error, "mock-key");
  }
  return { account_id: account.id, model_id: MOCK_MODEL_ID, defaults };
}

export async function setupRealProviderOnboarding(
  input: RealProviderInput
): Promise<OnboardingResult> {
  let account: ProviderAccount;
  try {
    account = await createProviderAccount({
      provider: input.preset.id,
      name: input.name.trim(),
      backend: input.preset.backend,
      api_key: input.api_key,
      ...(input.base_url?.trim() ? { base_url: input.base_url.trim() } : {}),
    });
  } catch (error) {
    throw sanitizeError(error, input.api_key);
  }

  let modelId = input.model_id?.trim() ?? "";
  let modelExists = false;
  if (input.preset.supports_model_discovery) {
    try {
      const models = await discoverProviderModels(account.id);
      const chatModel =
        models.find((item) => item.purpose === "chat") ??
        models.find((item) => item.purpose !== "embedding");
      if (chatModel) {
        modelId = chatModel.model_id;
        modelExists = true;
      }
    } catch (error) {
      if (!modelId) throw sanitizeError(error, input.api_key);
    }
  }
  if (!modelId) {
    throw new Error("请填写或发现一个可用的 Chat 模型");
  }
  if (!modelExists) {
    try {
      await addControlPlaneModel(account.id, {
        model_id: modelId,
        purpose: "chat",
      });
    } catch (error) {
      if (!isConflict(error)) throw sanitizeError(error, input.api_key);
    }
  }
  let defaults: DefaultModels;
  try {
    defaults = await setDefaultModel("chat", account.id, modelId);
  } catch (error) {
    throw sanitizeError(error, input.api_key);
  }
  return { account_id: account.id, model_id: modelId, defaults };
}
