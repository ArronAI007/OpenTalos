// 草稿持久化：输入框内容只在本地保存，不上传服务端；任务草稿按 taskId 隔离。
const HOME_KEY = "opentalos.draft.home";

export interface DraftStorage {
  getItem(key: string): string | null;
  setItem(key: string, value: string): void;
  removeItem(key: string): void;
}

function defaultStorage(): DraftStorage | null {
  if (typeof window === "undefined") return null;
  try {
    return window.localStorage;
  } catch {
    return null;
  }
}

export function taskDraftKey(taskId: string): string {
  return `opentalos.draft.task.${taskId}`;
}

export function readDraft(key: string, storage: DraftStorage | null = defaultStorage()): string {
  try {
    return storage?.getItem(key) ?? "";
  } catch {
    return "";
  }
}

export function writeDraft(key: string, value: string, storage: DraftStorage | null = defaultStorage()): void {
  if (!storage) return;
  try {
    if (value.trim()) storage.setItem(key, value);
    else storage.removeItem(key);
  } catch {
    // 存储不可用（隐私模式/配额满）时静默降级为仅内存草稿。
  }
}

export function clearDraft(key: string, storage: DraftStorage | null = defaultStorage()): void {
  try {
    storage?.removeItem(key);
  } catch {
    // 同 writeDraft：存储失败不影响发送。
  }
}

export { HOME_KEY as HOME_DRAFT_KEY };
