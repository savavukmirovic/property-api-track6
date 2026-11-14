import type { IncomingMessage } from "node:http";

import { config } from "./config.js";
import { BffError } from "./errors.js";
import { getClientIp } from "./http.js";

type Bucket = { count: number; resetAt: number };

const buckets = new Map<string, Bucket>();

export function checkRateLimit(req: IncomingMessage): void {
  const key = getClientIp(req);
  const now = Date.now();
  const windowMs = 60_000;
  const existing = buckets.get(key);
  if (!existing || existing.resetAt <= now) {
    buckets.set(key, { count: 1, resetAt: now + windowMs });
    return;
  }
  existing.count += 1;
  if (existing.count > config.rateLimitPerMinute) {
    throw new BffError(429, {
      error: "rate_limited",
      message: "Too many requests. Try again in a minute.",
      kind: "rate_limited",
    });
  }
}