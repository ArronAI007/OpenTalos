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

export function modelConfigStatus(
  modelName: string | null | undefined
): ModelConfigStatus {
  if (modelName === undefined) return "loading";
  return modelName?.trim() ? "configured" : "missing";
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
    fetchConfig()
      .then((config) => {
        if (!active) return;
        setModelName(config.model_name);
        setStatus(modelConfigStatus(config.model_name));
      })
      .catch(() => {
        if (active) setStatus("unknown");
      });
    return () => {
      active = false;
    };
  }, []);

  const ensureConfigured = useCallback(async (): Promise<boolean> => {
    if (status === "configured" || status === "unknown") return true;
    if (status === "missing") return false;
    return refresh();
  }, [refresh, status]);

  return { status, modelName, refresh, ensureConfigured };
}
