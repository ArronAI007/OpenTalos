/**
 * Continue-command mapping for local Agent sessions.
 *
 * Only sources whose CLI syntax we can verify get a command; anything else
 * returns `null` with a reason instead of guessing (011 FR-006/FR-007).
 */

export interface ResumePlan {
  command: string | null;
  reason?: string;
}

const UNSUPPORTED = "该来源暂不支持一键继续";
const NO_CWD = "会话未记录工作目录";

// `pi --resume` opens the interactive picker; resuming a specific id needs `--session`.
const TEMPLATES: Record<string, string> = {
  codex: "codex resume",
  "claude-code": "claude --resume",
  pi: "pi --session",
};

// Callers hand us either source ids ("claude-code") or display labels ("Claude Code").
const ALIASES: Record<string, string> = {
  Codex: "codex",
  "Claude Code": "claude-code",
  Pi: "pi",
  "DeepSeek Harness": "dsh",
  WorkBuddy: "workbuddy",
  claude: "claude-code",
};

function resolveSource(source: string): string {
  return ALIASES[source] ?? source;
}

function shellQuote(value: string): string {
  return `'${value.replace(/'/g, "'\\''")}'`;
}

export function isResumable(source: string): boolean {
  return resolveSource(source) in TEMPLATES;
}

export function resumeFor(source: string, sessionId: string, cwd: string | null | undefined): ResumePlan {
  const template = TEMPLATES[resolveSource(source)];
  if (!template) return { command: null, reason: UNSUPPORTED };
  const tail = `${template} ${sessionId}`;
  if (!cwd) return { command: tail, reason: NO_CWD };
  return { command: `cd ${shellQuote(cwd)} && ${tail}` };
}
