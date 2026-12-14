import path from "node:path";
import type { NextConfig } from "next";

const nextConfig: NextConfig = {
  output: "standalone",
  outputFileTracingRoot: path.resolve(process.cwd(), "../.."),
  // The desktop shell (apps/desktop) loads the dev UI from http://127.0.0.1:<port>
  // while `next dev` is bound to the same port; without this Next blocks every
  // /_next/* dev resource requested from 127.0.0.1 (HMR included).
  allowedDevOrigins: ["127.0.0.1", "localhost"],
  // The Next dev overlay badge sits bottom-left and covered the sidebar's
  // "设置" entry in the desktop shell (which serves the dev build from source).
  // Runtime errors are still visible in the logs/console.
  devIndicators: false,
};

export default nextConfig;
