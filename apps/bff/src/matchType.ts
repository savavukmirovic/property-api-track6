import { config } from "./config.js";

/** Query is only a 10-digit BBL (optional spaces or hyphens), or undefined. */
export function parseQueryBbl(query: string): string | undefined {
  const trimmed = query.trim();
  const digits = trimmed.replace(/\D/g, "");
  if (digits.length !== 10 || !/^[\d\s-]+$/.test(trimmed)) {
    return undefined;
  }
  return digits;
}

export function deriveMatchType(
  query: string,
  resultBbl: string,
  confidence: number,
): "exact" | "fallback" {
  const queryBbl = parseQueryBbl(query);
  if (queryBbl !== undefined) {
    return queryBbl === resultBbl ? "exact" : "fallback";
  }
  return confidence >= config.exactMatchConfidence ? "exact" : "fallback";
}