import { config } from "./config.js";
import type { BffSearchResult } from "./contract.js";
import { BffError } from "./errors.js";
import { deriveMatchType } from "./matchType.js";

type GeoFeature = {
  properties?: {
    label?: string;
    name?: string;
    confidence?: number;
    match_type?: string;
    addendum?: { pad?: { bbl?: string; bin?: string } };
  };
};

/** GeoSearch autocomplete often omits confidence; use a provisional value for the pill. */
const AUTOCOMPLETE_CONFIDENCE = 0.8;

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

function confidenceOf(properties: GeoFeature["properties"], autocomplete: boolean): number | undefined {
  const raw = properties?.confidence;
  if (typeof raw === "number" && raw >= 0 && raw <= 1) {
    return raw;
  }
  if (autocomplete) {
    return AUTOCOMPLETE_CONFIDENCE;
  }
  return undefined;
}

function toResult(
  feature: GeoFeature,
  query: string,
  autocomplete: boolean,
): BffSearchResult | undefined {
  const pad = feature.properties?.addendum?.pad;
  const rawBbl = pad?.bbl;
  if (typeof rawBbl !== "string") {
    return undefined;
  }
  const bbl = normaliseBbl(rawBbl);
  const label = labelOf(feature);
  const confidence = confidenceOf(feature.properties, autocomplete);
  const geosearchMatchType = feature.properties?.match_type;
  if (!bbl || !label || confidence === undefined) {
    return undefined;
  }
  const matchType = deriveMatchType(query, bbl, confidence, geosearchMatchType);
  const bin = normaliseBin(pad?.bin);
  const detail =
    matchType === "fallback"
      ? `Fallback match — street matched, house number guessed · BBL ${bbl}${bin ? ` · BIN ${bin}` : ""}`
      : `BBL ${bbl}${bin ? ` · BIN ${bin}` : ""}`;
  return { bbl, bin, label, confidence, matchType, detail };
}

function parseCollection(query: string, body: unknown, autocomplete: boolean): BffSearchResult[] {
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
    const result = toResult(feature, query, autocomplete);
    if (!result || seen.has(result.bbl)) {
      continue;
    }
    seen.add(result.bbl);
    out.push(result);
  }
  return out;
}

async function fetchGeoSearch(
  path: string,
  q: string,
  size: number,
  autocomplete: boolean,
): Promise<BffSearchResult[]> {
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
    return parseCollection(q, await response.json(), autocomplete);
  } catch {
    throw new BffError(502, {
      error: "upstream_unavailable",
      message: "NYC GeoSearch is not reachable",
      kind: "upstream_down",
    });
  }
}

export async function geosearchAutocomplete(q: string): Promise<BffSearchResult[]> {
  return fetchGeoSearch("/v2/autocomplete", q, 5, true);
}

export async function geosearchSearch(q: string, size: number): Promise<BffSearchResult[]> {
  return fetchGeoSearch("/v2/search", q, size, false);
}