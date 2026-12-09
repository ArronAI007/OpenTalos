import { describe, expect, test } from "vitest";

import { clearDraft, readDraft, taskDraftKey, writeDraft } from "./draft-storage";

function memoryStorage() {
  const values = new Map<string, string>();
  return {
    getItem: (key: string) => values.get(key) ?? null,
    setItem: (key: string, value: string) => void values.set(key, value),
    removeItem: (key: string) => void values.delete(key),
  };
}

describe("draft storage", () => {
  test("round-trips a draft and clears empty values", () => {
    const storage = memoryStorage();
    expect(readDraft("home", storage)).toBe("");
    writeDraft("home", "半句草稿", storage);
    expect(readDraft("home", storage)).toBe("半句草稿");
    writeDraft("home", "   ", storage);
    expect(readDraft("home", storage)).toBe("");
  });

  test("namespaces task drafts by id", () => {
    expect(taskDraftKey("task-1")).not.toBe(taskDraftKey("task-2"));
    const storage = memoryStorage();
    writeDraft(taskDraftKey("task-1"), "first", storage);
    clearDraft(taskDraftKey("task-1"), storage);
    expect(readDraft(taskDraftKey("task-1"), storage)).toBe("");
  });
});
