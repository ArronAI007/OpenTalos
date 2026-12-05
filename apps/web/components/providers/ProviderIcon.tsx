const BRANDS: Record<string, { bg: string; fg: string; mark: string }> = {
  anthropic: { bg: "#D97757", fg: "#ffffff", mark: "A" },
  openai: { bg: "#10A37F", fg: "#ffffff", mark: "◎" },
  "openai-responses": { bg: "#10A37F", fg: "#ffffff", mark: "◎" },
  "google-gemini": { bg: "#4285F4", fg: "#ffffff", mark: "G" },
  "google-gemini-native": { bg: "#4285F4", fg: "#ffffff", mark: "G" },
  deepseek: { bg: "#4D6BFE", fg: "#ffffff", mark: "D" },
  moonshot: { bg: "#111827", fg: "#ffffff", mark: "K" },
  zhipu: { bg: "#2563EB", fg: "#ffffff", mark: "Z" },
  minimax: { bg: "#F97316", fg: "#ffffff", mark: "M" },
  qwen: { bg: "#6D28D9", fg: "#ffffff", mark: "Q" },
  mistral: { bg: "#F59E0B", fg: "#ffffff", mark: "M" },
  groq: { bg: "#F43F5E", fg: "#ffffff", mark: "G" },
  xai: { bg: "#111827", fg: "#ffffff", mark: "X" },
  openrouter: { bg: "#6366F1", fg: "#ffffff", mark: "R" },
  together: { bg: "#0EA5E9", fg: "#ffffff", mark: "T" },
  siliconflow: { bg: "#14B8A6", fg: "#ffffff", mark: "S" },
  ollama: { bg: "#111827", fg: "#ffffff", mark: "O" },
  lmstudio: { bg: "#8B5CF6", fg: "#ffffff", mark: "L" },
  codex: { bg: "#10A37F", fg: "#ffffff", mark: "C" },
  claude: { bg: "#D97757", fg: "#ffffff", mark: "C" },
  copilot: { bg: "#24292F", fg: "#ffffff", mark: "G" },
  "github-copilot": { bg: "#24292F", fg: "#ffffff", mark: "G" },
  gemini: { bg: "#4285F4", fg: "#ffffff", mark: "G" },
  antigravity: { bg: "#4285F4", fg: "#ffffff", mark: "A" },
  grok: { bg: "#111827", fg: "#ffffff", mark: "X" },
};

export function ProviderIcon({
  provider,
  size = 28,
}: {
  provider: string;
  size?: number;
}) {
  const brand =
    BRANDS[provider] ?? {
      bg: "#64748B",
      fg: "#ffffff",
      mark: (provider || "?").slice(0, 1).toUpperCase(),
    };
  return (
    <span
      aria-hidden="true"
      title={provider}
      className="inline-flex shrink-0 items-center justify-center rounded-md font-semibold"
      style={{
        width: size,
        height: size,
        background: brand.bg,
        color: brand.fg,
        fontSize: Math.max(11, size * 0.46),
      }}
    >
      {brand.mark}
    </span>
  );
}
