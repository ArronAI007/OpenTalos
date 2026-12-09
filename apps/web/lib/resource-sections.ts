export const RESOURCE_SECTION_IDS = [
  "agents",
  "instructions",
  "memory",
  "mcp",
  "skills",
  "hooks",
  "environment",
  "subagents",
  "commands",
  "plugins",
] as const;

export type ResourceSectionId = (typeof RESOURCE_SECTION_IDS)[number];

const RESOURCE_SECTION_SET = new Set<string>(RESOURCE_SECTION_IDS);

export function parseResourceSection(
  value: string | null | undefined
): ResourceSectionId {
  return value && RESOURCE_SECTION_SET.has(value)
    ? (value as ResourceSectionId)
    : "agents";
}

export function resourceSectionHref(section: ResourceSectionId): string {
  return section === "agents" ? "/resources" : `/resources?tab=${section}`;
}

export function maskEnvironmentContent(content: string): string {
  return content
    .split("\n")
    .map((line) => {
      const match = /^(\s*(?:export\s+)?[A-Za-z_][A-Za-z0-9_]*\s*=\s*)(.*)$/.exec(
        line
      );
      if (!match || !match[2]) return line;
      return `${match[1]}••••`;
    })
    .join("\n");
}

export function displayResourceContent(
  kind: string,
  content: string
): string {
  return kind === "env" ? maskEnvironmentContent(content) : content;
}

export function compareVersionsDescending(
  left: string | null,
  right: string | null
): number {
  return (right ?? "").localeCompare(left ?? "", undefined, {
    numeric: true,
    sensitivity: "base",
  });
}
