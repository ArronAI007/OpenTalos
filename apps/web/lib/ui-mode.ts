import { useEffect, useState } from "react";

export type UiMode = "simple" | "advanced";

export const UI_MODE_KEY = "opentalos.uiMode";
export const UI_MODE_CHANGED_EVENT = "opentalos-ui-mode-changed";

function storage(): Storage | null {
  try {
    return typeof localStorage === "undefined" ? null : localStorage;
  } catch {
    return null;
  }
}

export function readUiMode(): UiMode {
  try {
    return storage()?.getItem(UI_MODE_KEY) === "advanced" ? "advanced" : "simple";
  } catch {
    return "simple";
  }
}

export function writeUiMode(mode: UiMode): void {
  try {
    storage()?.setItem(UI_MODE_KEY, mode);
  } catch {
    // localStorage 不可用时只切换当前会话，不阻塞界面
  }
  if (typeof window !== "undefined") {
    window.dispatchEvent(new CustomEvent<UiMode>(UI_MODE_CHANGED_EVENT, { detail: mode }));
  }
}

export function useUiMode(): UiMode {
  const [mode, setMode] = useState<UiMode>("simple");
  useEffect(() => {
    // eslint-disable-next-line react-hooks/set-state-in-effect
    setMode(readUiMode());
    const onChange = (event: Event) => {
      const detail = (event as CustomEvent<UiMode>).detail;
      setMode(detail === "advanced" ? "advanced" : readUiMode());
    };
    window.addEventListener(UI_MODE_CHANGED_EVENT, onChange);
    return () => window.removeEventListener(UI_MODE_CHANGED_EVENT, onChange);
  }, []);
  return mode;
}
