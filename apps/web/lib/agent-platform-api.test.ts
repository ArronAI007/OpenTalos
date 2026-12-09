import { afterEach, describe, expect, test, vi } from "vitest";

import {
  agentCatalogUrl,
  getAgentLibraryItem,
} from "./agent-platform-api";

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("agentCatalogUrl", () => {
  test("encodes installed and search filters", () => {
    expect(
      agentCatalogUrl("http://localhost:8400/", {
        installedOnly: true,
        query: "Claude Code",
      })
    ).toBe(
      "http://localhost:8400/api/agent-platform/catalog?installed_only=true&q=Claude+Code"
    );
  });

  test("requests revealed environment content explicitly", async () => {
    const fetchMock = vi.fn().mockResolvedValue({
      ok: true,
      json: async () => ({
        id: "item-1",
        kind: "env",
        name: "secrets",
        content: "TOKEN=secret",
      }),
    });
    vi.stubGlobal("fetch", fetchMock);

    await getAgentLibraryItem("item-1", { revealSecret: true });

    expect(fetchMock).toHaveBeenCalledWith(
      "http://localhost:8400/api/agent-platform/library/item-1?reveal_secret=true",
      { cache: "no-store" }
    );
  });
});
