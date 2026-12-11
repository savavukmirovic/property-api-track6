import { DEFAULT_AUTH_SECRET } from "./accounts.js";

const DEFAULT_API = "http://localhost:8000";
const DEFAULT_GEOSEARCH = "https://geosearch.planninglabs.nyc";

type Env = Record<string, string | undefined>;

/** An empty variable counts as unset: compose passes `${NAME:-}` as "". */
function value(env: Env, name: string): string | undefined {
  const found = env[name];
  return found === undefined || found.trim() === "" ? undefined : found;
}

export function loadConfig(env: Env) {
  return {
    host: value(env, "HOST") ?? "0.0.0.0",
    port: Number(value(env, "PORT") ?? 3001),
    apiBaseUrl: (value(env, "API_BASE_URL") ?? DEFAULT_API).replace(/\/$/, ""),
    geosearchBaseUrl: (value(env, "GEOSEARCH_BASE_URL") ?? DEFAULT_GEOSEARCH).replace(/\/$/, ""),
    authSecret: value(env, "AUTH_SECRET") ?? DEFAULT_AUTH_SECRET,
    demoEmail: value(env, "DEMO_EMAIL") ?? "demo@example.com",
    demoPassword: value(env, "DEMO_PASSWORD") ?? "demo",
    // The reviewer (`make reviewer`): an account only with a strong AUTH_SECRET.
    reviewerEmail: value(env, "REVIEWER_EMAIL") ?? "",
    reviewerName: value(env, "REVIEWER_NAME") ?? "",
    reviewerPasswordHash: value(env, "REVIEWER_PASSWORD_HASH") ?? "",
    // The API's token for the reviewer's routes; sent only for a signed-in reviewer.
    internalApiToken: value(env, "INTERNAL_API_TOKEN") ?? "",
    accessTtlSeconds: 15 * 60,
    refreshTtlSeconds: 7 * 24 * 60 * 60,
    rateLimitPerMinute: Number(value(env, "RATE_LIMIT_PER_MINUTE") ?? 120),
    exactMatchConfidence: Number(value(env, "EXACT_MATCH_CONFIDENCE") ?? 0.95),
    // A request body larger than this is refused (413) before it is parsed.
    maxBodyBytes: 64 * 1024,
  } as const;
}

export type Config = ReturnType<typeof loadConfig>;

export const config: Config = loadConfig(process.env);
