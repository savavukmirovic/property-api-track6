import path from "node:path";
import { fileURLToPath } from "node:url";
import type { NextConfig } from "next";

const appDirectory = path.dirname(fileURLToPath(import.meta.url));
const monorepoRoot = path.join(appDirectory, "../..");

const bffUrl = process.env["BFF_URL"] ?? "http://localhost:3001";

const nextConfig: NextConfig = {
  // Standalone output is what the Compose image runs. The tracing root is the
  // monorepo, so workspace packages are included in that server.
  output: "standalone",
  outputFileTracingRoot: monorepoRoot,
  // pnpm hoists dependencies to the repo root; explicit root avoids Turbopack
  // treating apps/web as the only resolution root (notably in Compose dev).
  turbopack: {
    root: monorepoRoot,
  },
  // @property/ui ships TypeScript and CSS Modules source, not a build.
  transpilePackages: ["@property/ui", "@property/design-tokens"],
  async rewrites() {
    return [
      {
        source: "/api/:path*",
        destination: `${bffUrl}/api/:path*`,
      },
    ];
  },
};

export default nextConfig;
