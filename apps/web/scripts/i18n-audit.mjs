#!/usr/bin/env node
/**
 * English-mode audit: switches the app to English, visits the main routes,
 * counts visible Chinese fragments (skipping [data-no-i18n] user content),
 * and writes screenshots plus a JSON report.
 *
 * Usage: node scripts/i18n-audit.mjs [--base http://127.0.0.1:3010] [--api http://127.0.0.1:8400]
 */
import { mkdir, writeFile } from "node:fs/promises";
import { chromium } from "playwright";

const arg = (name, fallback) => {
  const index = process.argv.indexOf(`--${name}`);
  return index >= 0 ? process.argv[index + 1] : fallback;
};

const BASE = arg("base", "http://127.0.0.1:3010");
const API = arg("api", "http://127.0.0.1:8400");
const OUT = new URL("../e2e/screenshots/i18n/", import.meta.url).pathname;
const ROUTES = [
  "/", "/settings", "/usage", "/resources", "/providers", "/routing",
  "/routing-groups", "/agents", "/memory", "/mcp", "/skills", "/eval",
  "/subscriptions", "/conversations", "/runs", "/gateway", "/security",
  "/privacy", "/plugins", "/deepresearch", "/agentrl", "/quick",
];

async function settings(patch) {
  const response = await fetch(`${API}/api/settings`, {
    method: patch ? "PATCH" : "GET",
    headers: { "Content-Type": "application/json" },
    body: patch ? JSON.stringify({ settings: patch }) : undefined,
  });
  if (!response.ok) throw new Error(`settings ${response.status}`);
  return (await response.json()).settings;
}

const COUNT_SCRIPT = () => {
  const skip = "script,style,code,pre,textarea,[data-no-i18n]";
  const walker = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
  const samples = new Set();
  let total = 0;
  while (walker.nextNode()) {
    const node = walker.currentNode;
    if (node.parentElement?.closest(skip)) continue;
    const text = (node.textContent ?? "").trim();
    if (!/[\u4e00-\u9fff]/.test(text)) continue;
    total += 1;
    samples.add(text.slice(0, 80));
  }
  return { total, samples: [...samples].slice(0, 12) };
};

await mkdir(OUT, { recursive: true });
const previous = await settings();
const report = [];
let total = 0;
const browser = await chromium.launch({
  channel: "chrome",
  headless: true,
  args: ["--no-sandbox", "--disable-gpu", "--disable-dev-shm-usage"],
});
try {
  const context = await browser.newContext();
  await context.addInitScript(() => localStorage.setItem("opentalos.language", "en"));
  const page = await context.newPage();
  await settings({ language: "en" });
  for (const route of ROUTES) {
    await page.goto(`${BASE}${route}`, { waitUntil: "domcontentloaded", timeout: 45000 });
    await page.evaluate(() => localStorage.setItem("opentalos.language", "en"));
    await page.reload({ waitUntil: "domcontentloaded", timeout: 45000 });
    await page.waitForTimeout(2500);
    const result = await page.evaluate(COUNT_SCRIPT);
    await page.screenshot({ path: `${OUT}${route.replaceAll("/", "_") || "home"}.png`, fullPage: true });
    total += result.total;
    report.push({ route, chinese_nodes: result.total, samples: result.samples });
    const status = result.total === 0 ? "ok" : `${result.total} zh`;
    console.log(`${route.padEnd(18)} ${status}`);
  }
} finally {
  await browser.close();
  await settings({ language: previous.language });
  await writeFile(`${OUT}report.json`, JSON.stringify({ total, report }, null, 2));
}
console.log(`\nvisible Chinese text nodes: ${total}`);
console.log(`report: ${OUT}report.json`);
process.exit(total === 0 ? 0 : 1);
