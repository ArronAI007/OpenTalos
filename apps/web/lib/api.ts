export const API_URL = process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8400";

export interface Task { id: string; title: string; agent_type: string; updated_at: string; pinned: boolean; starred: boolean; archived: boolean; project_id: string | null; agent_id?: string | null; agent_name?: string | null }

// 后端 SQLite 用 0/1 存 pinned/starred/archived；统一在此处归一为 boolean，组件层只见 boolean。
// project_id 两端同为 string | null，无需转换，随 Omit 直通。
type RawTask = Omit<Task, "pinned" | "starred" | "archived"> & { pinned: number; starred: number; archived: number };
function toTask(raw: RawTask): Task {
  return { ...raw, pinned: Boolean(raw.pinned), starred: Boolean(raw.starred), archived: Boolean(raw.archived) };
}

// PATCH /api/tasks/{id} 的字段集合，至少给一个（后端全空返回 422）。
// project_id 显式传 null 表示移出项目（后端按 model_fields_set 区分"未传入"与"显式 null"）。
export interface TaskPatch { title?: string; pinned?: boolean; starred?: boolean; archived?: boolean; project_id?: string | null; agent_id?: string | null }
export interface Project { id: string; name: string; created_at: string }
export interface StoredMessage {
  id: number;
  // summary 是服务端压缩检查点；正常 /messages 会过滤，类型保留用于旧数据/防御性处理。
  kind: "user" | "assistant" | "tool" | "stopped" | "summary";
  content: string;
  created_at: string;
}
export interface AppConfig { model_name: string | null; agent_types: string[]; skills_reachable: boolean | null }
export interface SkillSummary {
  name: string;
  description: string;
  added: boolean;
  tags: string[];
  usage_count: number;
}
export interface SkillsResponse {
  reachable: boolean;
  skills: SkillSummary[];
  error?: string;
}
export interface SkillCandidate { relative_path: string; name: string; description: string }
export interface GithubImportSkipped { name: string; reason: string }
export interface GithubImportResult { imported: string[]; skipped: GithubImportSkipped[] }

async function fetchJson<T>(input: string, init?: RequestInit): Promise<T> {
  const res = await fetch(input, init);
  if (!res.ok) {
    throw new Error(`API ${res.status} ${res.statusText}`);
  }
  return res.json() as Promise<T>;
}

export async function fetchConfig(): Promise<AppConfig> {
  return fetchJson<AppConfig>(`${API_URL}/api/config`, { cache: "no-store" });
}
// 任务列表 URL 拼接：纯函数以便单测。archived=true 拉归档列表，其余情况走主列表（无 query）。
export function tasksUrl(options?: { archived?: boolean }): string {
  return `${API_URL}/api/tasks${options?.archived ? "?archived=1" : ""}`;
}
export async function listTasks(options?: { archived?: boolean }): Promise<Task[]> {
  return fetchJson<{ tasks: RawTask[] }>(tasksUrl(options), { cache: "no-store" }).then((d) => d.tasks.map(toTask));
}
export async function createTask(agentId?: string): Promise<Task> {
  return fetchJson<RawTask>(`${API_URL}/api/tasks`, {
    method: "POST", headers: { "Content-Type": "application/json" },
    body: JSON.stringify(agentId ? { agent_id: agentId } : {}),
  }).then(toTask);
}

export interface CustomAgent {
  id: string; created_at: string; name: string; description: string;
  system_prompt: string; skills: string[]; source_prompt: string;
}
export async function listCustomAgents(): Promise<CustomAgent[]> {
  return fetchJson<{ agents: CustomAgent[] }>(`${API_URL}/api/agents`, { cache: "no-store" }).then((d) => d.agents);
}
// 生成失败时后端返回 502 + detail（模型报错/输出无法解析），原样抛给调用方展示。
export interface AgentDraft {
  name: string;
  description: string;
  system_prompt: string;
  skills: string[];
  source_prompt: string;
}

export async function previewAgent(prompt: string): Promise<AgentDraft> {
  return fetchJson<AgentDraft>(`${API_URL}/api/agents/preview`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ prompt }),
  });
}

export async function createAgentDraft(draft: AgentDraft): Promise<CustomAgent> {
  return fetchJson<CustomAgent>(`${API_URL}/api/agents`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(draft),
  });
}

export async function updateCustomAgent(id: string, draft: AgentDraft): Promise<CustomAgent> {
  return fetchJson<CustomAgent>(`${API_URL}/api/agents/${id}`, {
    method: "PATCH",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(draft),
  });
}

export async function generateAgent(prompt: string): Promise<CustomAgent> {
  const res = await fetch(`${API_URL}/api/agents/generate`, {
    method: "POST", headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ prompt }),
  });
  if (!res.ok) {
    const detail = await res.json().then((d) => (typeof d?.detail === "string" ? d.detail : null)).catch(() => null);
    throw new Error(detail ?? `API ${res.status} ${res.statusText}`);
  }
  return res.json() as Promise<CustomAgent>;
}
export async function deleteCustomAgent(id: string): Promise<void> {
  const res = await fetch(`${API_URL}/api/agents/${id}`, { method: "DELETE" });
  if (!res.ok) throw new Error(`API ${res.status} ${res.statusText}`);
}
export async function getTask(id: string): Promise<Task> {
  return fetchJson<RawTask>(`${API_URL}/api/tasks/${id}`, { cache: "no-store" }).then(toTask);
}
export async function updateTask(id: string, patch: TaskPatch): Promise<Task> {
  return fetchJson<RawTask>(`${API_URL}/api/tasks/${id}`, {
    method: "PATCH",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(patch),
  }).then(toTask);
}
export async function deleteTask(id: string): Promise<void> {
  // 204 无响应体，不能走 fetchJson 的 res.json()，仅校验状态码。
  const res = await fetch(`${API_URL}/api/tasks/${id}`, { method: "DELETE" });
  if (!res.ok) {
    throw new Error(`API ${res.status} ${res.statusText}`);
  }
}
export async function listMessages(taskId: string): Promise<StoredMessage[]> {
  return fetchJson<{ messages: StoredMessage[] }>(`${API_URL}/api/tasks/${taskId}/messages`, { cache: "no-store" }).then((d) => d.messages);
}
export async function deleteTurn(taskId: string, messageId: number): Promise<void> {
  // 删整轮（user 行 + 其后直到下一 user 前的所有行）；204 无响应体，仅校验状态码（同 deleteTask）。
  const res = await fetch(`${API_URL}/api/tasks/${taskId}/messages/${messageId}`, { method: "DELETE" });
  if (!res.ok) {
    throw new Error(`API ${res.status} ${res.statusText}`);
  }
}
export async function respondToApproval(taskId: string, approvalId: string, approved: boolean): Promise<void> {
  // 副作用工具的审批决定；结果由流内的 approval_resolved 事件回流（这里不本地改状态）。
  const res = await fetch(`${API_URL}/api/tasks/${taskId}/approvals/${approvalId}`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ approved }),
  });
  if (!res.ok) {
    throw new Error(`API ${res.status} ${res.statusText}`);
  }
}
export async function steerTask(taskId: string, content: string): Promise<boolean> {
  // 运行中注入纠偏消息；无活动轮次返回 409 → false（调用方据此提示或改走普通发送）。
  const res = await fetch(`${API_URL}/api/tasks/${taskId}/steer`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ content }),
  });
  if (res.status === 409) return false;
  if (!res.ok) throw new Error(`API ${res.status} ${res.statusText}`);
  return true;
}
export async function listProjects(): Promise<Project[]> {
  return fetchJson<{ projects: Project[] }>(`${API_URL}/api/projects`, { cache: "no-store" }).then((d) => d.projects);
}
export async function createProject(name: string): Promise<Project> {
  return fetchJson<Project>(`${API_URL}/api/projects`, {
    method: "POST", headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ name }),
  });
}
export async function listSkills(): Promise<SkillsResponse> {
  return fetchJson<SkillsResponse>(`${API_URL}/api/skills`, { cache: "no-store" });
}

// 这两个函数手动读一次非 2xx 响应体里的 detail 展示给用户（400/502 时比通用 fetchJson 的
// "API 状态码 状态文本"更有用），不改 fetchJson 的通用行为，避免影响其他调用点。
async function postJsonWithDetail<T>(url: string, body: unknown): Promise<T> {
  const res = await fetch(url, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
  if (!res.ok) {
    const data = await res.json().catch(() => null);
    const detail = data && typeof data.detail === "string" ? data.detail : null;
    throw new Error(detail ?? `请求失败（HTTP ${res.status}）`);
  }
  return res.json() as Promise<T>;
}

export async function scanGithubSkills(repoUrl: string): Promise<SkillCandidate[]> {
  return postJsonWithDetail<{ candidates: SkillCandidate[] }>(`${API_URL}/api/skills/github/scan`, {
    repo_url: repoUrl,
  }).then((d) => d.candidates);
}

export async function importGithubSkills(repoUrl: string, relativePaths: string[]): Promise<GithubImportResult> {
  return postJsonWithDetail<GithubImportResult>(`${API_URL}/api/skills/github/import`, {
    repo_url: repoUrl,
    relative_paths: relativePaths,
  });
}

export async function addMySkill(name: string): Promise<void> {
  const res = await fetch(`${API_URL}/api/my-skills/${encodeURIComponent(name)}`, { method: "POST" });
  if (!res.ok) throw new Error(`API ${res.status} ${res.statusText}`);
}

export async function removeMySkill(name: string): Promise<void> {
  const res = await fetch(`${API_URL}/api/my-skills/${encodeURIComponent(name)}`, { method: "DELETE" });
  if (!res.ok) throw new Error(`API ${res.status} ${res.statusText}`);
}

export async function uploadSkill(file: File): Promise<{ name: string }> {
  const formData = new FormData();
  formData.append("file", file);
  const res = await fetch(`${API_URL}/api/skill-upload`, { method: "POST", body: formData });
  if (!res.ok) {
    const data = await res.json().catch(() => null);
    const detail = data && typeof data.detail === "string" ? data.detail : null;
    throw new Error(detail ?? `请求失败（HTTP ${res.status}）`);
  }
  return res.json();
}

export interface SkillFile {
  path: string;
  content: string | null;
  content_b64?: string | null;
}
export interface SkillDetail {
  name: string;
  description: string;
  frontmatter_yaml: string | null;
  tags: string[];
  usage_count: number;
  added: boolean;
  updated_at: string;
  files: SkillFile[];
  directories: string[];
}

export async function getSkillDetail(name: string): Promise<SkillDetail> {
  return fetchJson<SkillDetail>(`${API_URL}/api/skills/${encodeURIComponent(name)}`, { cache: "no-store" });
}

export async function suggestSkillUsage(name: string, description: string): Promise<string[]> {
  const data = await fetchJson<{ items: string[] }>(
    `${API_URL}/api/skills/${encodeURIComponent(name)}/usage-examples`,
    { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ description }) }
  );
  return data.items;
}

export interface TaskAttachmentMeta {
  id: string;
  task_id: string;
  name: string;
  mime_type: string;
  size: number;
  created_at: string;
}

export interface TaskAttachmentDetail extends TaskAttachmentMeta {
  content: string;
}

async function attachmentError(response: Response): Promise<Error> {
  const data = await response.json().catch(() => null);
  const detail = data && typeof data.detail === "string" ? data.detail : null;
  return new Error(detail ?? `API ${response.status} ${response.statusText}`);
}

export async function uploadTaskAttachment(
  taskId: string,
  attachment: { name: string; type: string; content: string },
): Promise<TaskAttachmentMeta> {
  const form = new FormData();
  form.append("file", new Blob([attachment.content], { type: attachment.type || "text/plain" }), attachment.name);
  const response = await fetch(`${API_URL}/api/tasks/${taskId}/attachments`, {
    method: "POST",
    body: form,
  });
  if (!response.ok) throw await attachmentError(response);
  return response.json() as Promise<TaskAttachmentMeta>;
}

export async function uploadTaskAttachments(
  taskId: string,
  attachments?: Array<{ name: string; type: string; content: string }>,
): Promise<TaskAttachmentMeta[]> {
  const uploaded: TaskAttachmentMeta[] = [];
  for (const attachment of attachments ?? []) {
    uploaded.push(await uploadTaskAttachment(taskId, attachment));
  }
  return uploaded;
}

export async function listTaskAttachments(taskId: string): Promise<TaskAttachmentMeta[]> {
  return fetchJson<{ attachments: TaskAttachmentMeta[] }>(
    `${API_URL}/api/tasks/${taskId}/attachments`,
    { cache: "no-store" },
  ).then((data) => data.attachments);
}

export async function getTaskAttachment(taskId: string, attachmentId: string): Promise<TaskAttachmentDetail> {
  return fetchJson<TaskAttachmentDetail>(
    `${API_URL}/api/tasks/${taskId}/attachments/${attachmentId}`,
    { cache: "no-store" },
  );
}

export async function deleteTaskAttachment(taskId: string, attachmentId: string): Promise<void> {
  const response = await fetch(`${API_URL}/api/tasks/${taskId}/attachments/${attachmentId}`, {
    method: "DELETE",
  });
  if (!response.ok) throw await attachmentError(response);
}

export interface ProjectFileMeta {
  id: string;
  project_id: string;
  name: string;
  mime_type: string;
  size: number;
  created_at: string;
}

export interface ProjectFileDetail extends ProjectFileMeta {
  content: string;
}

export async function uploadProjectFile(
  projectId: string,
  attachment: { name: string; type: string; content: string },
): Promise<ProjectFileMeta> {
  const form = new FormData();
  form.append("file", new Blob([attachment.content], { type: attachment.type || "text/plain" }), attachment.name);
  const response = await fetch(`${API_URL}/api/projects/${projectId}/files`, {
    method: "POST",
    body: form,
  });
  if (!response.ok) throw await attachmentError(response);
  return response.json() as Promise<ProjectFileMeta>;
}

export async function listProjectFiles(projectId: string): Promise<ProjectFileMeta[]> {
  return fetchJson<{ files: ProjectFileMeta[] }>(
    `${API_URL}/api/projects/${projectId}/files`,
    { cache: "no-store" },
  ).then((data) => data.files);
}

export async function getProjectFile(projectId: string, fileId: string): Promise<ProjectFileDetail> {
  return fetchJson<ProjectFileDetail>(
    `${API_URL}/api/projects/${projectId}/files/${fileId}`,
    { cache: "no-store" },
  );
}

export async function deleteProjectFile(projectId: string, fileId: string): Promise<void> {
  const response = await fetch(`${API_URL}/api/projects/${projectId}/files/${fileId}`, {
    method: "DELETE",
  });
  if (!response.ok) throw await attachmentError(response);
}

export interface KnowledgeChunk {
  id: string;
  source_type: "project_file" | "task_attachment" | string;
  source_id: string;
  name: string;
  content: string;
  chunk_index: number;
  project_id: string | null;
  task_id: string | null;
  score: number;
}

export type KnowledgeRetrievalMode = "hybrid" | "lexical";

export interface KnowledgeSearchResult {
  chunks: KnowledgeChunk[];
  retrieval: KnowledgeRetrievalMode;
}

export async function searchKnowledgeDetailed(
  query: string,
  options: { taskId?: string; projectId?: string | null; limit?: number } = {},
): Promise<KnowledgeSearchResult> {
  const params = new URLSearchParams({ q: query });
  if (options.taskId) params.set("task_id", options.taskId);
  if (options.projectId) params.set("project_id", options.projectId);
  if (options.limit) params.set("limit", String(options.limit));
  return fetchJson<KnowledgeSearchResult>(
    `${API_URL}/api/knowledge/search?${params.toString()}`,
    { cache: "no-store" },
  );
}

export async function searchKnowledge(
  query: string,
  options: { taskId?: string; projectId?: string | null; limit?: number } = {},
): Promise<KnowledgeChunk[]> {
  return searchKnowledgeDetailed(query, options).then((data) => data.chunks);
}

export interface KnowledgeSource {
  source_type: "project_file" | "task_attachment" | string;
  source_id: string;
  name: string;
  project_id: string | null;
  task_id: string | null;
  chunk_count: number;
  indexed_at: string;
}

export interface KnowledgeSourcesResponse {
  sources: KnowledgeSource[];
  total_sources: number;
  total_chunks: number;
}

export async function listKnowledgeSources(): Promise<KnowledgeSourcesResponse> {
  return fetchJson<KnowledgeSourcesResponse>(`${API_URL}/api/knowledge/sources`, { cache: "no-store" });
}

export interface KnowledgeReindexResult extends KnowledgeSourcesResponse {
  indexed_chunks: number;
}

export async function reindexKnowledge(): Promise<KnowledgeReindexResult> {
  return fetchJson<KnowledgeReindexResult>(`${API_URL}/api/knowledge/reindex`, { method: "POST" });
}
