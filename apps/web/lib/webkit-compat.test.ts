import { existsSync, readFileSync, readdirSync, statSync } from "node:fs";
import path from "node:path";
import { describe, expect, test } from "vitest";

/**
 * macOS 12's WKWebView (the desktop shell's webview) predates regex lookbehind:
 * evaluating `(?<=...)` or `(?<!...)` at module scope throws
 * "SyntaxError: Invalid regular expression: invalid group specifier name" and
 * kills the entire chunk. The markdown pipeline is bundled into the chat page,
 * so one such regex blanks the conversation view forever.
 *
 * `mdast-util-gfm-autolink-literal` ships a redundant lookbehind, which is why
 * it is patched through pnpm (`patches/`). This test keeps that patch in place
 * and catches a dependency bump that reintroduces lookbehind in the markdown
 * stack.
 */
const WATCHED_PACKAGES = [
  "mdast-util-",
  "micromark-",
  "remark-",
  "rehype-",
  "highlight.js",
  "lowlight",
  "react-markdown",
  "unified",
  "vfile-",
  "unist-",
];

const LOOKBEHIND = /\(\?<[=!]/;
const PNPM_DIR = path.resolve(process.cwd(), "node_modules", ".pnpm");

function stripComments(source: string): string {
  // Highlight grammars document unsupported lookbehinds in comments; only real
  // regex literals break the webview.
  return source
    .replace(/\/\*[\s\S]*?\*\//g, "")
    .replace(/(^|[^:])\/\/.*$/gm, "$1");
}

function packageFiles(): string[] {
  if (!existsSync(PNPM_DIR)) return [];
  const files: string[] = [];
  const seen = new Set<string>();
  const push = (dir: string) => {
    for (const entry of readdirSync(dir)) {
      const full = path.join(dir, entry);
      const stat = statSync(full);
      if (stat.isDirectory()) push(full);
      else if (/\.(m?js|cjs)$/.test(entry)) files.push(full);
    }
  };
  for (const entry of readdirSync(PNPM_DIR)) {
    const nestedRoot = path.join(PNPM_DIR, entry, "node_modules");
    if (!existsSync(nestedRoot)) continue;
    for (const name of readdirSync(nestedRoot)) {
      if (!WATCHED_PACKAGES.some((prefix) => name.startsWith(prefix))) continue;
      const packageDir = path.join(nestedRoot, name);
      if (!statSync(packageDir).isDirectory()) continue;
      const marker = `${entry}/${name}`;
      if (seen.has(marker)) continue;
      seen.add(marker);
      push(packageDir);
    }
  }
  return files;
}

describe("webkit compatibility of the markdown stack", () => {
  test("no regex lookbehind ships to the desktop webview", () => {
    const offenders: string[] = [];
    for (const file of packageFiles()) {
      const source = stripComments(readFileSync(file, "utf-8"));
      if (LOOKBEHIND.test(source)) {
        offenders.push(path.relative(process.cwd(), file));
      }
    }
    expect(
      offenders,
      `lookbehind breaks macOS 12 WKWebView; patch or replace the dependency: ${offenders.join(", ")}`
    ).toEqual([]);
  });
});
