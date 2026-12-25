import { describe, expect, test } from "vitest";

import { extractArtifacts } from "./artifacts";
import type { UiMessage } from "./chat-events";

function assistant(id: string, content: string): UiMessage {
  return { kind: "assistant", id, content };
}

describe("extractArtifacts", () => {
  test("returns latest markdown responses and code/csv/json blocks first", () => {
    const messages: UiMessage[] = [
      { kind: "user", id: "u1", content: "分析一下" },
      assistant(
        "a1",
        "# 第一版报告\n内容\n```csv\nname,value\na,1\nb,2\n```"
      ),
      assistant(
        "a2",
        "## 最终结论\n```json\n{\"ok\":true}\n```\n```python\nprint('hi')\n```"
      ),
    ];

    const artifacts = extractArtifacts(messages);
    expect(artifacts.map((item) => `${item.kind}:${item.title}`)).toEqual([
      "code:代码 #2",
      "json:JSON #1",
      "markdown:最终结论",
      "csv:CSV #1",
      "markdown:第一版报告",
    ]);
    expect(artifacts[3].content).toContain("name,value");
    expect(artifacts[0].language).toBe("python");
  });

  test("ignores empty or streaming assistant content and user messages", () => {
    const messages: UiMessage[] = [
      { kind: "user", id: "u1", content: "hello" },
      assistant("a1", "   "),
    ];
    expect(extractArtifacts(messages)).toEqual([]);
  });
});
