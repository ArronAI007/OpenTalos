import Image from "next/image";

const ASSETS: Record<string, string> = {
  anthropic: "anthropic",
  openai: "openai",
  "openai-responses": "openai",
  "google-gemini": "gemini-color",
  "google-gemini-native": "gemini-color",
  deepseek: "deepseek-color",
  moonshot: "moonshot",
  zhipu: "zhipu-color",
  minimax: "minimax-color",
  qwen: "qwen-color",
  mistral: "mistral-color",
  groq: "groq",
  xai: "xai",
  openrouter: "openrouter",
  together: "together-color",
  ollama: "ollama",
  lmstudio: "lmstudio",
  codex: "openai",
  claude: "claude-color",
  copilot: "copilot-color",
  "github-copilot": "copilot-color",
  gemini: "gemini-color",
  antigravity: "antigravity-color",
  grok: "grok",
  azure: "azureai-color",
  vertex: "vertexai-color",
  "google-vertex": "vertexai-color",
};

const FALLBACK: Record<string, { bg: string; fg: string; mark: string }> = {
  stepfun: { bg: "#111827", fg: "#ffffff", mark: "S" },
  "openai-compatible": { bg: "#64748B", fg: "#ffffff", mark: "+" },
  "anthropic-compatible": { bg: "#D97757", fg: "#ffffff", mark: "+" },
  mock: { bg: "#64748B", fg: "#ffffff", mark: "M" },
};

export function ProviderIcon({
  provider,
  size = 28,
}: {
  provider: string;
  size?: number;
}) {
  const asset = ASSETS[provider];
  if (asset) {
    return (
      <span
        className="inline-flex shrink-0 items-center justify-center rounded-md bg-white/90 ring-1 ring-black/5"
        style={{ width: size, height: size, padding: Math.max(2, size * 0.12) }}
      >
        <Image
          src={`/icons/providers/${asset}.svg`}
          alt={`${provider} logo`}
          width={size}
          height={size}
          unoptimized
          className="h-full w-full object-contain"
        />
      </span>
    );
  }
  const brand =
    FALLBACK[provider] ?? {
      bg: "#64748B",
      fg: "#ffffff",
      mark: (provider || "?").slice(0, 1).toUpperCase(),
    };
  return (
    <span
      aria-label={provider}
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
