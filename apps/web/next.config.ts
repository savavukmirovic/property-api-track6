import path from "node:path";
import { fileURLToPath } from "node:url";
import type { NextConfig } from "next";

const appDirectory = path.dirname(fileURLToPath(import.meta.url));

const nextConfig: NextConfig = {
  // Standalone output is what the Compose image runs. The tracing root is the
  // monorepo, so workspace packages are included in that server.
  output: "standalone",
  outputFileTracingRoot: path.join(appDirectory, "../.."),
  // @property/ui ships TypeScript and CSS Modules source, not a build.
  transpilePackages: ["@property/ui", "@property/design-tokens"],
};

export default nextConfig;
