import { describe, expect, test } from "vitest";

import {
  compareVersionsDescending,
  maskEnvironmentContent,
  parseResourceSection,
  resourceSectionHref,
} from "./resource-sections";

describe("resource section navigation", () => {
  test("parses known sections and falls back to agents", () => {
    expect(parseResourceSection("memory")).toBe("memory");
    expect(parseResourceSection("environment")).toBe("environment");
    expect(parseResourceSection("unknown")).toBe("agents");
    expect(parseResourceSection(null)).toBe("agents");
  });

  test("uses a deep link for non-default sections", () => {
    expect(resourceSectionHref("agents")).toBe("/resources");
    expect(resourceSectionHref("memory")).toBe("/resources?tab=memory");
  });
});

describe("resource presentation", () => {
  test("masks environment values without hiding variable names", () => {
    expect(
      maskEnvironmentContent(
        "OPENAI_API_KEY=sk-secret\nEMPTY=\n# keep this comment"
      )
    ).toBe("OPENAI_API_KEY=••••\nEMPTY=\n# keep this comment");
  });

  test("sorts dotted versions numerically", () => {
    const versions = ["1.9.0", "1.10.0", "2.0.0"].sort(
      compareVersionsDescending
    );
    expect(versions).toEqual(["2.0.0", "1.10.0", "1.9.0"]);
  });
});
