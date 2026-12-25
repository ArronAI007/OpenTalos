export interface ChatAttachment {
  id: string;
  name: string;
  size: number;
  type: string;
  content: string;
}

export const MAX_ATTACHMENTS = 5;
export const MAX_ATTACHMENT_BYTES = 512 * 1024;
export const MAX_TOTAL_ATTACHMENT_BYTES = 1_500_000;

const TEXT_EXTENSIONS = new Set([
  "txt", "md", "markdown", "csv", "tsv", "json", "jsonl", "yaml", "yml",
  "xml", "html", "htm", "css", "js", "jsx", "mjs", "cjs", "ts", "tsx",
  "py", "go", "rs", "java", "c", "h", "cpp", "hpp", "sh", "bash", "zsh",
  "sql", "toml", "ini", "cfg", "conf", "log", "env",
]);

export const ATTACHMENT_ACCEPT = [
  ...Array.from(TEXT_EXTENSIONS).map((ext) => `.${ext}`),
  "text/*",
  "application/json",
].join(",");

function extensionOf(name: string): string {
  const parts = name.toLowerCase().split(".");
  return parts.length > 1 ? parts[parts.length - 1] : "";
}

export function isSupportedTextFile(file: Pick<File, "name" | "type">): boolean {
  const ext = extensionOf(file.name);
  if (TEXT_EXTENSIONS.has(ext)) return true;
  return (
    file.type.startsWith("text/") ||
    file.type === "application/json" ||
    file.type === "application/javascript" ||
    file.type === "application/xml"
  );
}

async function fileText(file: File): Promise<string> {
  if (typeof file.text === "function") return file.text();
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => resolve(String(reader.result ?? ""));
    reader.onerror = () => reject(reader.error ?? new Error("读取文件失败"));
    reader.readAsText(file);
  });
}

let fileCounter = 0;

export async function readAttachmentFile(file: File): Promise<ChatAttachment> {
  if (file.size > MAX_ATTACHMENT_BYTES) {
    const limitMb = (MAX_ATTACHMENT_BYTES / 1024 / 1024).toFixed(1);
    throw new Error(`文件过大：${file.name}（单文件不超过 ${limitMb} MB）`);
  }
  if (!isSupportedTextFile(file)) {
    throw new Error(`暂不支持该文件类型：${file.name}（支持 txt/md/csv/json/代码等文本文件）`);
  }
  const content = await fileText(file);
  fileCounter += 1;
  return {
    id: `attachment-${Date.now()}-${fileCounter}`,
    name: file.name,
    size: file.size,
    type: file.type || "text/plain",
    content,
  };
}

export function formatFileSize(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / 1024 / 1024).toFixed(1)} MB`;
}

function languageOf(name: string): string {
  const ext = extensionOf(name);
  const aliases: Record<string, string> = {
    tsx: "tsx", jsx: "jsx", py: "python", sh: "bash", zsh: "bash",
    yml: "yaml", md: "markdown", markdown: "markdown", jsonl: "json",
  };
  return aliases[ext] ?? ext;
}

export function formatMessageWithAttachments(
  text: string,
  attachments: ChatAttachment[],
): string {
  const trimmed = text.trim();
  if (attachments.length === 0) return trimmed;
  const blocks = attachments.map((attachment) => {
    const lang = languageOf(attachment.name);
    return [
      `---`,
      `附件：${attachment.name}（${formatFileSize(attachment.size)}）`,
      `\`\`\`${lang}`,
      attachment.content,
      `\`\`\``,
    ].join("\n");
  });
  return [trimmed || "请阅读并处理附件。", ...blocks].join("\n\n");
}
