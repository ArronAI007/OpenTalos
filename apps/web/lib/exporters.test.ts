import { describe, expect, test } from "vitest";

import type { TaskArtifact } from "./artifacts";
import { artifactExport, safeFilename } from "./exporters";

const markdown: TaskArtifact = {
  id: "a:md",
  kind: "markdown",
  title: "周报/总结: 第一版?",
  content: "# 周报\n内容",
  messageId: "a",
};

const csv: TaskArtifact = {
  id: "a:block-1",
  kind: "csv",
  title: "CSV #1",
  content: "name,value\na,1",
  messageId: "a",
};

describe("artifact exporters", () => {
  test("sanitizes filenames", () => {
    expect(safeFilename("周报/总结: 第一版?", "md")).toBe("周报-总结-第一版.md");
    expect(safeFilename("   ", "docx")).toBe("opentalos-artifact.docx");
  });

  test("returns markdown, csv and docx payloads", () => {
    const md = artifactExport(markdown, "md");
    expect(md.filename).toBe("周报-总结-第一版.md");
    expect(md.mime).toContain("text/markdown");
    expect(md.data).toBe(markdown.content);

    const csvPayload = artifactExport(csv, "csv");
    expect(csvPayload.filename).toBe("CSV-1.csv");
    expect(csvPayload.mime).toContain("text/csv");

    const docx = artifactExport(markdown, "docx");
    expect(docx.filename).toBe("周报-总结-第一版.docx");
    expect(docx.mime).toContain("wordprocessingml");
    expect(docx.data).toBeInstanceOf(Uint8Array);
  });
});
