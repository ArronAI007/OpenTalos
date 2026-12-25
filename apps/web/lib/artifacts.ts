import type { UiMessage } from "./chat-events";

export type ArtifactKind = "markdown" | "code" | "csv" | "json";

export interface TaskArtifact {
  id: string;
  kind: ArtifactKind;
  title: string;
  language?: string;
  content: string;
  messageId: string;
}

const FENCE_RE = /```([A-Za-z0-9_+-]*)\r?\n([\s\S]*?)```/g;

function titleFromMarkdown(content: string, fallback: string): string {
  const heading = content
    .split("\n")
    .map((line) => line.trim())
    .find((line) => /^#{1,6}\s+/.test(line));
  if (heading) return heading.replace(/^#{1,6}\s+/, "").slice(0, 48);
  const firstLine = content.trim().split("\n")[0]?.trim() ?? "";
  return (firstLine || fallback).slice(0, 48);
}

export function extractArtifacts(messages: UiMessage[]): TaskArtifact[] {
  const result: TaskArtifact[] = [];
  let assistantIndex = 0;
  for (const message of messages) {
    if (message.kind !== "assistant" || !message.content.trim()) continue;
    assistantIndex += 1;
    const content = message.content.trim();
    result.push({
      id: `${message.id}:markdown`,
      kind: "markdown",
      title: titleFromMarkdown(content, `回复 ${assistantIndex}`),
      content,
      messageId: message.id,
    });

    let blockIndex = 0;
    for (const match of message.content.matchAll(FENCE_RE)) {
      const language = (match[1] || "").toLowerCase();
      const code = match[2].trim();
      if (!code) continue;
      blockIndex += 1;
      const kind: ArtifactKind =
        language === "csv" || language === "tsv"
          ? "csv"
          : language === "json"
            ? "json"
            : "code";
      const label = language || "text";
      result.push({
        id: `${message.id}:block-${blockIndex}`,
        kind,
        title: `${kind === "code" ? "代码" : label.toUpperCase()} #${blockIndex}`,
        language: language || undefined,
        content: code,
        messageId: message.id,
      });
    }
  }
  return result.reverse();
}
