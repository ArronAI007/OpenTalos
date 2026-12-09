// Gateway client names are transport-level (codex / opentalos-local); the
// quota table shows product-level Agent names instead.
const AGENT_NAMES: Record<string, string> = {
  codex: "Codex",
  pi: "Pi",
  opentalos: "OpenTalos",
  "opentalos-local": "OpenTalos",
};

export function normalizeAgentName(name: string): string {
  const trimmed = name.trim();
  return AGENT_NAMES[trimmed.toLowerCase()] ?? trimmed;
}
