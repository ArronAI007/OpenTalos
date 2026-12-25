// @vitest-environment jsdom

import { describe, expect, test } from "vitest";

import {
  formatFileSize,
  formatMessageWithAttachments,
  isSupportedTextFile,
  MAX_ATTACHMENT_BYTES,
  readAttachmentFile,
} from "./attachments";

describe("attachments", () => {
  test("supports common text/code files and rejects binary types", () => {
    expect(isSupportedTextFile({ name: "notes.md", type: "" })).toBe(true);
    expect(isSupportedTextFile({ name: "data.csv", type: "" })).toBe(true);
    expect(isSupportedTextFile({ name: "app.py", type: "" })).toBe(true);
    expect(isSupportedTextFile({ name: "photo.png", type: "image/png" })).toBe(false);
    expect(isSupportedTextFile({ name: "archive.zip", type: "application/zip" })).toBe(false);
  });

  test("reads text file content and rejects oversized/unsupported files", async () => {
    const file = new File(["# 标题\n内容"], "plan.md", { type: "text/markdown" });
    const attachment = await readAttachmentFile(file);
    expect(attachment.name).toBe("plan.md");
    expect(attachment.content).toBe("# 标题\n内容");

    const unsupported = new File(["x"], "photo.png", { type: "image/png" });
    await expect(readAttachmentFile(unsupported)).rejects.toThrow("暂不支持该文件类型");

    const oversized = new File(["x"], "big.txt", { type: "text/plain" });
    Object.defineProperty(oversized, "size", { value: MAX_ATTACHMENT_BYTES + 1 });
    await expect(readAttachmentFile(oversized)).rejects.toThrow("文件过大");
  });

  test("formats attachments into a fenced context block for the model", () => {
    const text = "请总结这份文档";
    expect(formatMessageWithAttachments(text, [])).toBe(text);
    const formatted = formatMessageWithAttachments(text, [
      { id: "1", name: "plan.md", size: 12, type: "text/markdown", content: "# 标题" },
    ]);
    expect(formatted).toContain("请总结这份文档");
    expect(formatted).toContain("附件：plan.md（12 B）");
    expect(formatted).toContain("```markdown\n# 标题\n```");
    expect(formatMessageWithAttachments("", [
      { id: "1", name: "a.txt", size: 1, type: "text/plain", content: "x" },
    ])).toContain("请阅读并处理附件。");
  });

  test("formats human-readable sizes", () => {
    expect(formatFileSize(512)).toBe("512 B");
    expect(formatFileSize(2048)).toBe("2.0 KB");
    expect(formatFileSize(2 * 1024 * 1024)).toBe("2.0 MB");
  });
});
