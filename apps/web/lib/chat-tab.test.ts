import { describe, expect, test } from "vitest";

import { hrefForTab, tabFromSearch } from "./chat-tab";

describe("chat tab URL state", () => {
  test("reads chat, trace and the runs shortcut", () => {
    expect(tabFromSearch("")).toBe("chat");
    expect(tabFromSearch("?tab=trace")).toBe("trace");
    expect(tabFromSearch("?tab=runs")).toBe("trace");
  });

  test("builds a shareable URL for each tab", () => {
    expect(hrefForTab("/", "trace")).toBe("/?tab=trace");
    expect(hrefForTab("/t/task-1", "trace")).toBe("/t/task-1?tab=trace");
    expect(hrefForTab("/t/task-1", "chat")).toBe("/t/task-1");
  });
});
