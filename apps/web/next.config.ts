import path from "node:path";
import type { NextConfig } from "next";

const nextConfig: NextConfig = {
  output: "standalone",
  outputFileTracingRoot: path.resolve(process.cwd(), "../.."),
  // The desktop shell (apps/desktop) loads the dev UI from http://127.0.0.1:<port>
  // while `next dev` is bound to the same port; without this Next blocks every
  // /_next/* dev resource requested from 127.0.0.1 (HMR included).
  allowedDevOrigins: ["127.0.0.1", "localhost"],
};

export default nextConfig;
