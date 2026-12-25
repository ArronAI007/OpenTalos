import type { KnowledgeChunk } from "./api";

export const KNOWLEDGE_START = "<!-- opentalos-knowledge -->";
export const KNOWLEDGE_END = "<!-- /opentalos-knowledge -->";

export function formatKnowledgeContext(chunks: KnowledgeChunk[]): string {
  if (chunks.length === 0) return "";
  const lines = chunks.map((chunk, index) => `[${index + 1}] ${chunk.name}: ${chunk.content}`);
  return [
    KNOWLEDGE_START,
    "以下是本地知识库检索到的参考资料，回答时请用 [来源：文件名] 标注引用：",
    ...lines,
    KNOWLEDGE_END,
  ].join("\n");
}

export function stripKnowledgeContext(content: string): string {
  const pattern = new RegExp(`<!-- opentalos-knowledge -->[\\s\\S]*?<!-- /opentalos-knowledge -->\\s*`, "g");
  return content.replace(pattern, "").trim();
}

export function uniqueKnowledgeSourceNames(chunks: KnowledgeChunk[]): string[] {
  const names: string[] = [];
  for (const chunk of chunks) {
    if (!names.includes(chunk.name)) names.push(chunk.name);
  }
  return names;
}
