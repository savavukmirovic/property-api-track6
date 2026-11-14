const DEFAULT_API = "http://localhost:8000";
const DEFAULT_GEOSEARCH = "https://geosearch.planninglabs.nyc";

export const config = {
  host: process.env["HOST"] ?? "0.0.0.0",
  port: Number(process.env["PORT"] ?? 3001),
  apiBaseUrl: (process.env["API_BASE_URL"] ?? DEFAULT_API).replace(/\/$/, ""),
  geosearchBaseUrl: (process.env["GEOSEARCH_BASE_URL"] ?? DEFAULT_GEOSEARCH).replace(/\/$/, ""),
  authSecret: process.env["AUTH_SECRET"] ?? "dev-only-change-in-production",
  demoEmail: process.env["DEMO_EMAIL"] ?? "demo@example.com",
  demoPassword: process.env["DEMO_PASSWORD"] ?? "demo",
  accessTtlSeconds: 15 * 60,
  refreshTtlSeconds: 7 * 24 * 60 * 60,
  rateLimitPerMinute: Number(process.env["RATE_LIMIT_PER_MINUTE"] ?? 120),
  exactMatchConfidence: Number(process.env["EXACT_MATCH_CONFIDENCE"] ?? 0.95),
} as const;