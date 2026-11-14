import { config } from "./config.js";
import type { BffSearchResult } from "./contract.js";
import { BffError } from "./errors.js";
import { deriveMatchType } from "./matchType.js";

type GeoFeature = {
  properties?: {
    label?: string;
    name?: string;
    confidence?: number;
    addendum?: { pad?: { bbl?: string; bin?: string } };
  };
};

function labelOf(feature: GeoFeature): string | undefined {
  const props = feature.properties;
  if (!props) {
    return undefined;
  }
  for (const key of ["label", "name"] as const) {
    const value = props[key];
    if (typeof value === "string" && value.trim()) {
      return value.trim();
    }
  }
  return undefined;
}

function normaliseBbl(raw: string): string | undefined {
  const digits = raw.replace(/\D/g, "");
  return digits.length === 10 ? digits : undefined;
}

function normaliseBin(raw: unknown): string | null {
  if (typeof raw !== "string") {
    return null;
  }
  const digits = raw.replace(/\D/g, "");
  if (digits.length !== 7) {
    return null;
  }
  const asNumber = Number(digits);
  if (asNumber >= 1_000_000 && asNumber <= 5_000_000) {
    return null;
  }
  return digits;
}

function toResult(feature: GeoFeature, matchType: "exact" | "fallback"): BffSearchResult | undefined {
  const pad = feature.properties?.addendum?.pad;
  const rawBbl = pad?.bbl;
  if (typeof rawBbl !== "string") {
    return undefined;
  }
  const bbl = normaliseBbl(rawBbl);
  const label = labelOf(feature);
  const confidence = feature.properties?.confidence;
  if (!bbl || !label || typeof confidence !== "number" || confidence < 0 || confidence > 1) {
    return undefined;
  }
  const bin = normaliseBin(pad?.bin);
  const detail =
    matchType === "fallback"
      ? `Fallback match — street matched, house number guessed · BBL ${bbl}${bin ? ` · BIN ${bin}` : ""}`
      : `BBL ${bbl}${bin ? ` · BIN ${bin}` : ""}`;
  return { bbl, bin, label, confidence, matchType, detail };
}

function parseCollection(query: string, body: unknown): BffSearchResult[] {
  const features = (body as { features?: GeoFeature[] }).features;
  if (!Array.isArray(features)) {
    throw new BffError(502, {
      error: "upstream_unavailable",
      message: "NYC GeoSearch returned an unexpected response",
      kind: "upstream_down",
    });
  }
  const out: BffSearchResult[] = [];
  const seen = new Set<string>();
  for (const feature of features) {
    const confidence = feature.properties?.confidence;
    const rawBbl = feature.properties?.addendum?.pad?.bbl;
    const normalised = typeof rawBbl === "string" ? normaliseBbl(rawBbl) : undefined;
    const matchType =
      typeof confidence === "number" && normalised
        ? deriveMatchType(query, normalised, confidence)
        : "fallback";
    const result = toResult(feature, matchType);
    if (!result || seen.has(result.bbl)) {
      continue;
    }
    seen.add(result.bbl);
    out.push(result);
  }
  return out;
}

async function fetchGeoSearch(path: string, q: string, size: number): Promise<BffSearchResult[]> {
  const url = new URL(`${config.geosearchBaseUrl}${path}`);
  url.searchParams.set("text", q);
  if (path.endsWith("/search")) {
    url.searchParams.set("size", String(size));
  }
  try {
    const response = await fetch(url, { signal: AbortSignal.timeout(12_000) });
    if (!response.ok) {
      throw new Error(`status ${response.status}`);
    }
    return parseCollection(q, await response.json());
  } catch {
    throw new BffError(502, {
      error: "upstream_unavailable",
      message: "NYC GeoSearch is not reachable",
      kind: "upstream_down",
    });
  }
}

export async function geosearchAutocomplete(q: string): Promise<BffSearchResult[]> {
  return fetchGeoSearch("/v2/autocomplete", q, 5);
}
