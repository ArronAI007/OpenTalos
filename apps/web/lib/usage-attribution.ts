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


// A model can appear both as a bare id and as provider/account/id. The
// Provider column already disambiguates, so keep the shortest unique suffix.
export function canonicalModelNames(names: string[]): string[] {
  const kept: string[] = [];
  for (const name of [...new Set(names.filter(Boolean))].sort((a, b) => a.length - b.length)) {
    if (kept.some((short) => name === short || name.endsWith(`/${short}`))) continue;
    kept.push(name);
  }
  return kept.sort();
}
