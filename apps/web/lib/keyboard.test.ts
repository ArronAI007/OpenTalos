import { describe, expect, test } from "vitest";

import { isTaskSearchShortcut } from "./keyboard";

describe("keyboard shortcuts", () => {
  test("accepts Cmd+K and Ctrl+K", () => {
    expect(isTaskSearchShortcut({ key: "k", metaKey: true, ctrlKey: false })).toBe(true);
    expect(isTaskSearchShortcut({ key: "K", metaKey: false, ctrlKey: true })).toBe(true);
  });

  test("ignores plain K, Alt+K and other keys", () => {
    expect(isTaskSearchShortcut({ key: "k", metaKey: false, ctrlKey: false })).toBe(false);
    expect(isTaskSearchShortcut({ key: "k", metaKey: true, ctrlKey: false, altKey: true })).toBe(false);
    expect(isTaskSearchShortcut({ key: "j", metaKey: true, ctrlKey: false })).toBe(false);
  });
});
