import type { AgentLibraryKind } from "@/lib/agent-platform-api";
import type { ResourceSectionId } from "@/lib/resource-sections";

export type ResourceSourceId =
  | "skills"
  | "mcp"
  | "customAgents"
  | "externalAgents"
  | "resources"
  | "library"
  | "memories"
  | "plugins";

export interface ResourceSourceState {
  status: "loading" | "ready" | "error";
  error: string | null;
}

export const RESOURCE_SOURCE_IDS: ResourceSourceId[] = [
  "skills",
  "mcp",
  "customAgents",
  "externalAgents",
  "resources",
  "library",
  "memories",
  "plugins",
];

export const RESOURCE_SOURCE_LABELS: Record<ResourceSourceId, string> = {
  skills: "技能",
  mcp: "MCP",
  customAgents: "自建 Agent",
  externalAgents: "本机 Agent",
  resources: "本机资源文件",
  library: "托管资源库",
  memories: "记忆",
  plugins: "插件",
};

export const INITIAL_SOURCE_STATES = Object.fromEntries(
  RESOURCE_SOURCE_IDS.map((id) => [
    id,
    { status: "loading", error: null } satisfies ResourceSourceState,
  ])
) as Record<ResourceSourceId, ResourceSourceState>;

export const LIBRARY_SECTIONS: Partial<
  Record<ResourceSectionId, AgentLibraryKind>
> = {
  instructions: "instructions",
  mcp: "mcp",
  skills: "skills",
  hooks: "hooks",
  environment: "env",
  subagents: "subagents",
  commands: "commands",
  plugins: "plugins",
};
