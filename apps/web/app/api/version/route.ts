import { readFile } from "node:fs/promises";
import path from "node:path";
import { NextResponse } from "next/server";

export const dynamic = "force-dynamic";

// The desktop supervisor probes this before reusing an already-listening web
// server. A leftover server from a previous install would otherwise be reused
// silently and the window would show a stale UI from the old build.
export async function GET() {
  // Baked at build time, so the answer describes the code that is running even
  // if the installed files were replaced underneath the process.
  const baked = process.env.NEXT_PUBLIC_OPENTALOS_VERSION;
  const root = process.env.OPENTALOS_RESOURCE_ROOT;
  if (!root) {
    return NextResponse.json({ version: baked ?? null, build_number: null });
  }
  try {
    const raw = await readFile(
      path.join(root, "runtime", "version.json"),
      "utf8"
    );
    const parsed = JSON.parse(raw) as {
      version?: unknown;
      build_number?: unknown;
    };
    return NextResponse.json({
      version: baked ?? (typeof parsed.version === "string" ? parsed.version : null),
      build_number:
        parsed.build_number === undefined || parsed.build_number === null
          ? null
          : String(parsed.build_number),
    });
  } catch {
    // Source checkouts have no bundled version.json; unknown identity keeps the
    // previous permissive behaviour.
    return NextResponse.json({ version: baked ?? null, build_number: null });
  }
}
