import { API_URL } from "./api";

export interface ImportedProvider {
  provider: string;
  name: string;
  backend: string;
  base_url: string;
  api_key: string;
  models: string[];
}

async function request<T>(url: string, body?: unknown): Promise<T> {
  const response = await fetch(url, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
  if (!response.ok) {
    const payload = await response.json().catch(() => null);
    throw new Error(payload?.detail ?? `API ${response.status}`);
  }
  return response.json() as Promise<T>;
}

export async function previewProviderImport(source: string, content: string) {
  return request<{ providers: ImportedProvider[]; count: number }>(
    `${API_URL}/api/model-control/import/preview`,
    { source, content }
  );
}

export async function applyProviderImport(source: string, content: string) {
  return request<{
    created: ImportedProvider[];
    skipped: Array<{ name: string; reason: string }>;
  }>(`${API_URL}/api/model-control/import/apply`, { source, content });
}
