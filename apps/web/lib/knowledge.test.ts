import { describe, expect, test } from "vitest";

import { formatKnowledgeContext, stripKnowledgeContext, uniqueKnowledgeSourceNames } from "./knowledge";
import type { KnowledgeChunk } from "./api";

const chunk = (name: string, content: string): KnowledgeChunk => ({
  id: name,
  source_type: "project_file",
  source_id: name,
  name,
  content,
  chunk_index: 0,
  project_id: "p1",
  task_id: null,
  score: 0.8,
});

describe("knowledge helpers", () => {
  test("formats retrieved chunks with citation instruction and markers", () => {
    const context = formatKnowledgeContext([chunk("guide.md", "部署流程"), chunk("notes.txt", "检查健康")]);
    expect(context).toContain("<!-- opentalos-knowledge -->");
    expect(context).toContain("[1] guide.md: 部署流程");
    expect(context).toContain("来源：文件名");
    expect(uniqueKnowledgeSourceNames([chunk("guide.md", "a"), chunk("guide.md", "b"), chunk("notes.txt", "c")]))
      .toEqual(["guide.md", "notes.txt"]);
  });

  test("strips knowledge context from the visible user message", () => {
    const original = formatKnowledgeContext([chunk("guide.md", "部署流程")]) + "\n\n请帮我总结";
    expect(stripKnowledgeContext(original)).toBe("请帮我总结");
    expect(stripKnowledgeContext("普通消息")).toBe("普通消息");
    expect(formatKnowledgeContext([])).toBe("");
  });
});
