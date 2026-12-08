import { afterEach, describe, expect, test, vi } from "vitest";

import { SyncConflictError, uploadBackup } from "@/lib/sync-api";

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("sync conflict parsing", () => {
  test("409 with version info becomes SyncConflictError", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(async () =>
        new Response(
          JSON.stringify({
            detail: {
              message: "remote backup differs",
              local: { version: "v1" },
              remote: { version: "v2", created_at: "2026-12-07T00:00:00Z" },
            },
          }),
          { status: 409, headers: { "Content-Type": "application/json" } }
        )
      )
    );
    const error = (await uploadBackup().catch((reason) => reason)) as SyncConflictError;
    expect(error).toBeInstanceOf(SyncConflictError);
    expect(error.local?.version).toBe("v1");
    expect(error.remote?.version).toBe("v2");
  });

  test("force=local is sent in the body", async () => {
    const fetchMock = vi.fn(async () =>
      new Response(JSON.stringify({ version: "v3", bytes: 10 }), {
        status: 200,
        headers: { "Content-Type": "application/json" },
      })
    );
    vi.stubGlobal("fetch", fetchMock);
    await uploadBackup("local");
    const init = (fetchMock.mock.calls[0] as unknown as [string, RequestInit])[1];
    expect(JSON.parse(String(init.body))).toEqual({ force: "local" });
  });

  test("other errors stay plain", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(async () => new Response(JSON.stringify({ detail: "boom" }), { status: 502 }))
    );
    await expect(uploadBackup()).rejects.toThrow("boom");
  });
});
