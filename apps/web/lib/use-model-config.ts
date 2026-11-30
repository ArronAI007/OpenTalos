"use client";

import { useCallback, useEffect, useState } from "react";

import { fetchConfig } from "./api";

export type ModelConfigStatus =
  | "loading"
  | "configured"
  | "missing"
  | "unknown";

export const MODEL_REQUIRED_MESSAGE =
  "消息未发送：请先配置并启用一个大模型。";

const RETRY_DELAYS_MS = [250, 500, 1000, 2000, 3000];

export function modelConfigStatus(
  modelName: string | null | undefined
): ModelConfigStatus {
  if (modelName === undefined) return "loading";
  return modelName?.trim() ? "configured" : "missing";
}

export function modelConfigLabel(
  status: ModelConfigStatus,
  modelName: string | null
): string {
  if (status === "loading") return "正在检测模型";
  if (status === "unknown") return "模型状态不可用";
  return modelName?.trim() || "模型未配置";
}

export function useModelConfig() {
  const [status, setStatus] = useState<ModelConfigStatus>("loading");
  const [modelName, setModelName] = useState<string | null>(null);

  const refresh = useCallback(async (): Promise<boolean> => {
    try {
      const config = await fetchConfig();
      setModelName(config.model_name);
      setStatus(modelConfigStatus(config.model_name));
      return Boolean(config.model_name?.trim());
    } catch {
      setStatus("unknown");
      return true;
    }
  }, []);

  useEffect(() => {
    let active = true;
    let retryIndex = 0;
    let retryTimer: ReturnType<typeof setTimeout> | undefined;
    let inFlight = false;

    const load = async () => {
      if (!active || inFlight) return;
      inFlight = true;
      try {
        const config = await fetchConfig();
        if (!active) return;
        setModelName(config.model_name);
        setStatus(modelConfigStatus(config.model_name));
        retryIndex = 0;
      } catch {
        if (!active) return;
        setStatus("unknown");
        const delay = RETRY_DELAYS_MS[Math.min(retryIndex, RETRY_DELAYS_MS.length - 1)];
        retryIndex += 1;
        retryTimer = setTimeout(() => void load(), delay);
      } finally {
        inFlight = false;
      }
    };

    const loadNow = () => {
      if (retryTimer) clearTimeout(retryTimer);
      retryTimer = undefined;
      retryIndex = 0;
      void load();
    };

    void load();
    window.addEventListener("focus", loadNow);
    document.addEventListener("visibilitychange", loadNow);
    return () => {
      active = false;
      if (retryTimer) clearTimeout(retryTimer);
      window.removeEventListener("focus", loadNow);
      document.removeEventListener("visibilitychange", loadNow);
    };
  }, []);

  const ensureConfigured = useCallback(async (): Promise<boolean> => {
    if (status === "configured" || status === "unknown") return true;
    if (status === "missing") return false;
    return refresh();
  }, [refresh, status]);

  return { status, modelName, refresh, ensureConfigured };
}
