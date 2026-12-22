import { afterEach, describe, expect, test, vi } from "vitest";

import { notifyDesktop } from "@/lib/desktop-api";

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("notifyDesktop", () => {
  test("prefers the pywebview bridge when present", async () => {
    const bridgeNotify = vi.fn().mockResolvedValue({ ok: true });
    vi.stubGlobal("window", { pywebview: { api: { notify: bridgeNotify } } });
    const result = await notifyDesktop("标题", "正文");
    expect(result.ok).toBe(true);
    expect(bridgeNotify).toHaveBeenCalledWith("标题", "正文");
  });

  test("falls back to /api/desktop/notify in a browser", async () => {
    const fetchMock = vi.fn().mockResolvedValue({
      ok: true,
      json: async () => ({ ok: true }),
    });
    vi.stubGlobal("window", undefined);
    vi.stubGlobal("fetch", fetchMock);
    const result = await notifyDesktop("标题", "正文");
    expect(result.ok).toBe(true);
    expect(fetchMock).toHaveBeenCalledTimes(1);
    const [url, init] = fetchMock.mock.calls[0];
    expect(String(url)).toContain("/api/desktop/notify");
    expect(init?.method).toBe("POST");
  });

  test("returns ok false when the fallback request fails", async () => {
    vi.stubGlobal("window", undefined);
    vi.stubGlobal("fetch", vi.fn().mockRejectedValue(new Error("offline")));
    const result = await notifyDesktop("标题", "正文");
    expect(result.ok).toBe(false);
  });
});
