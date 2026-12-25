// @vitest-environment jsdom

import { beforeEach, expect, test, vi } from "vitest";

import { readUiMode, UI_MODE_CHANGED_EVENT, UI_MODE_KEY, writeUiMode } from "./ui-mode";

beforeEach(() => {
  localStorage.clear();
});

test("defaults to simple mode and persists advanced mode", () => {
  expect(readUiMode()).toBe("simple");
  const listener = vi.fn();
  window.addEventListener(UI_MODE_CHANGED_EVENT, listener);
  writeUiMode("advanced");
  expect(localStorage.getItem(UI_MODE_KEY)).toBe("advanced");
  expect(readUiMode()).toBe("advanced");
  expect(listener).toHaveBeenCalledTimes(1);
  window.removeEventListener(UI_MODE_CHANGED_EVENT, listener);
  writeUiMode("simple");
  expect(readUiMode()).toBe("simple");
});
