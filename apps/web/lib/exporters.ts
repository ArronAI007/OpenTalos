import type { TaskArtifact } from "./artifacts";
import { buildDocx } from "./docx";

export type ExportFormat = "md" | "csv" | "docx";

export interface ExportPayload {
  filename: string;
  mime: string;
  data: string | Uint8Array;
}

export function safeFilename(title: string, extension: string): string {
  const base = title
    .trim()
    .replace(/[\\/:*?"<>|#]+/g, "-")
    .replace(/\s+/g, "-")
    .replace(/-+/g, "-")
    .replace(/^-|-$/g, "")
    .slice(0, 60);
  return `${base || "opentalos-artifact"}.${extension}`;
}

export function artifactExport(artifact: TaskArtifact, format: ExportFormat): ExportPayload {
  if (format === "docx") {
    return {
      filename: safeFilename(artifact.title, "docx"),
      mime: "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
      data: buildDocx(artifact.title, artifact.content),
    };
  }
  if (format === "csv") {
    return {
      filename: safeFilename(artifact.title, "csv"),
      mime: "text/csv;charset=utf-8",
      data: artifact.content,
    };
  }
  return {
    filename: safeFilename(artifact.title, "md"),
    mime: "text/markdown;charset=utf-8",
    data: artifact.content,
  };
}

export function saveExport(payload: ExportPayload): void {
  if (typeof document === "undefined") return;
  const blobPart =
    typeof payload.data === "string"
      ? payload.data
      : (payload.data.buffer.slice(
          payload.data.byteOffset,
          payload.data.byteOffset + payload.data.byteLength,
        ) as ArrayBuffer);
  const blob = new Blob([blobPart], { type: payload.mime });
  const url = URL.createObjectURL(blob);
  const link = document.createElement("a");
  link.href = url;
  link.download = payload.filename;
  document.body.appendChild(link);
  link.click();
  link.remove();
  URL.revokeObjectURL(url);
}
