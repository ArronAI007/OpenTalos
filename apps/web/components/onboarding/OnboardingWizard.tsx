"use client";

import { useCallback, useEffect, useMemo, useState } from "react";

import { listModelControlPresets, type ProviderPreset } from "@/lib/model-control-api";
import {
  dismissOnboarding,
  loadOnboardingState,
  setupMockOnboarding,
  setupRealProviderOnboarding,
  type OnboardingState,
} from "@/lib/onboarding";

function focusComposer(): void {
  if (typeof document === "undefined") return;
  const target = document.querySelector<HTMLTextAreaElement>("textarea");
  target?.focus();
}

export function OnboardingWizard({ onReady }: { onReady?: () => void } = {}) {
  const [state, setState] = useState<OnboardingState | null>(null);
  const [presets, setPresets] = useState<ProviderPreset[]>([]);
  const [presetId, setPresetId] = useState("openai");
  const [name, setName] = useState("");
  const [apiKey, setApiKey] = useState("");
  const [baseUrl, setBaseUrl] = useState("");
  const [modelId, setModelId] = useState("");
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState<string | null>(null);
  const [completed, setCompleted] = useState(false);
  const [dismissed, setDismissed] = useState(false);

  const retry = useCallback(() => {
    setMessage(null);
    void loadOnboardingState().then((next) => setState(next));
  }, []);

  useEffect(() => {
    let cancelled = false;
    void loadOnboardingState().then((next) => {
      if (!cancelled) setState(next);
    });
    void listModelControlPresets()
      .then((items) => {
        if (cancelled) return;
        setPresets(items);
        const firstReal = items.find((item) => item.id !== "mock") ?? items[0];
        if (firstReal) {
          setPresetId(firstReal.id);
          setBaseUrl(firstReal.default_base_url ?? "");
        }
      })
      .catch(() => {
        if (!cancelled) setPresets([]);
      });
    return () => {
      cancelled = true;
    };
  }, []);

  const selectedPreset = useMemo(
    () => presets.find((item) => item.id === presetId) ?? null,
    [presets, presetId]
  );

  const visible = Boolean(
    state &&
      state.status === "ready" &&
      state.needs_onboarding &&
      !state.dismissed &&
      !dismissed
  );

  const closeAndSkip = useCallback(() => {
    dismissOnboarding();
    setDismissed(true);
  }, []);

  useEffect(() => {
    if (!visible || completed) return;
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === "Escape") closeAndSkip();
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [visible, completed, closeAndSkip]);

  const finish = useCallback(() => {
    setCompleted(true);
    setBusy(false);
    focusComposer();
    onReady?.();
  }, [onReady]);

  const run = useCallback(async (action: () => Promise<unknown>) => {
    setBusy(true);
    setMessage(null);
    try {
      await action();
      finish();
    } catch (error) {
      setBusy(false);
      setMessage(error instanceof Error ? error.message : "配置失败，请重试");
    }
  }, [finish]);

  if (dismissed || (state?.status === "ready" && !state.needs_onboarding) || state?.dismissed) {
    return dismissed ? (
      <div className="mx-auto w-full max-w-3xl px-4 pt-4 text-sm">
        <a href="/providers" className="text-accent hover:underline">
          前往 Provider 配置
        </a>
      </div>
    ) : null;
  }

  if (!state) {
    return (
      <div className="mx-auto w-full max-w-3xl px-4 pt-4 text-sm text-text-secondary" aria-busy="true">
        正在检查模型配置…
      </div>
    );
  }

  if (state.status === "error") {
    return (
      <div className="mx-auto w-full max-w-3xl px-4 pt-4">
        <div role="alert" className="flex items-center justify-between gap-3 rounded-xl border border-red-500/30 bg-red-500/5 px-4 py-3 text-sm">
          <span className="break-words text-red-500">{state.error ?? "无法读取模型配置"}</span>
          <button
            type="button"
            onClick={retry}
            className="rounded-md bg-text px-3 py-1.5 text-sm font-medium text-white"
          >
            重试
          </button>
        </div>
      </div>
    );
  }

  return (
    <section className="mx-auto w-full max-w-3xl px-4 pt-4">
      <div className="rounded-xl border border-border bg-surface p-4 shadow-sm">
        <div className="flex flex-wrap items-start justify-between gap-2">
          <div>
            <h2 className="text-base font-semibold">开始使用 OpenTalos</h2>
            <p className="mt-1 text-sm text-text-secondary">
              选择一个 Provider 并保存默认模型，或先用 Mock 模式体验。
            </p>
          </div>
          <button
            type="button"
            onClick={closeAndSkip}
            className="rounded-md px-2 py-1 text-sm text-text-secondary hover:bg-sidebar hover:text-text"
          >
            稍后配置
          </button>
        </div>

        {completed ? (
          <div className="mt-3 flex flex-wrap items-center gap-3">
            <span className="text-sm font-medium text-emerald-500">已完成</span>
            <a href="/providers" className="text-sm text-accent hover:underline">
              前往 Provider 配置
            </a>
          </div>
        ) : (
          <>
            {message && (
              <div role="alert" className="mt-3 rounded-lg border border-red-500/30 bg-red-500/5 px-3 py-2 text-sm text-red-500 break-words">
                {message}
              </div>
            )}

            <div className="mt-4 flex flex-wrap items-center gap-2">
              <button
                type="button"
                disabled={busy || !state.mock_available}
                onClick={() => void run(() => setupMockOnboarding())}
                className="rounded-lg bg-accent px-3 py-2 text-sm font-medium text-white disabled:opacity-50"
              >
                Mock 模式立即体验
              </button>
              <a href="/providers" className="text-sm text-text-secondary hover:underline">
                前往 Provider 配置
              </a>
            </div>

            <form
              className="mt-4 grid gap-3 border-t border-border pt-4 sm:grid-cols-2"
              onSubmit={(event) => {
                event.preventDefault();
                if (!selectedPreset) {
                  setMessage("请选择 Provider 预设");
                  return;
                }
                if (!name.trim() || !apiKey.trim()) {
                  setMessage("请填写账号名称和 API Key");
                  return;
                }
                void run(() =>
                  setupRealProviderOnboarding({
                    preset: selectedPreset,
                    name,
                    api_key: apiKey,
                    base_url: baseUrl,
                    model_id: modelId,
                  })
                );
              }}
            >
              <label className="grid gap-1 text-sm" htmlFor="onboarding-preset">
                <span>Provider 预设</span>
                <select
                  id="onboarding-preset"
                  value={presetId}
                  onChange={(event) => {
                    const next = event.target.value;
                    setPresetId(next);
                    const preset = presets.find((item) => item.id === next);
                    setBaseUrl(preset?.default_base_url ?? "");
                  }}
                  className="rounded-md border border-border bg-background px-2 py-1.5"
                >
                  {presets
                    .filter((item) => item.id !== "mock")
                    .map((item) => (
                      <option key={item.id} value={item.id}>
                        {item.label}
                      </option>
                    ))}
                </select>
              </label>
              <label className="grid gap-1 text-sm" htmlFor="onboarding-name">
                <span>账号名称</span>
                <input
                  id="onboarding-name"
                  value={name}
                  onChange={(event) => setName(event.target.value)}
                  className="rounded-md border border-border bg-background px-2 py-1.5"
                />
              </label>
              <label className="grid gap-1 text-sm" htmlFor="onboarding-key">
                <span>API Key</span>
                <input
                  id="onboarding-key"
                  type="password"
                  autoComplete="off"
                  value={apiKey}
                  onChange={(event) => setApiKey(event.target.value)}
                  className="rounded-md border border-border bg-background px-2 py-1.5"
                />
              </label>
              <label className="grid gap-1 text-sm" htmlFor="onboarding-base-url">
                <span>Base URL</span>
                <input
                  id="onboarding-base-url"
                  value={baseUrl}
                  onChange={(event) => setBaseUrl(event.target.value)}
                  className="rounded-md border border-border bg-background px-2 py-1.5"
                />
              </label>
              <label className="grid gap-1 text-sm sm:col-span-2" htmlFor="onboarding-model">
                <span>模型 ID（手动回退，可选）</span>
                <input
                  id="onboarding-model"
                  value={modelId}
                  onChange={(event) => setModelId(event.target.value)}
                  className="rounded-md border border-border bg-background px-2 py-1.5"
                />
              </label>
              <div className="sm:col-span-2">
                <button
                  type="submit"
                  disabled={busy}
                  className="rounded-lg bg-text px-3 py-2 text-sm font-medium text-white disabled:opacity-50"
                >
                  保存并开始
                </button>
              </div>
            </form>
          </>
        )}
      </div>
    </section>
  );
}
