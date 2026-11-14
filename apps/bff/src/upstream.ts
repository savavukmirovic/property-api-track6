import type { components } from "@property/shared";

import { config } from "./config.js";
import { coalesce } from "./coalesce.js";
import { BffError } from "./errors.js";
import {
  cacheProfile,
  cachedProfileSnapshot,
  invalidateProfileCache,
  shapeProfile,
} from "./shapeProfile.js";
import type { ShapedPropertyProfile } from "./contract.js";

type PropertyProfile = components["schemas"]["PropertyProfile"];

async function fetchProperty(bbl: string): Promise<PropertyProfile> {
  const url = `${config.apiBaseUrl}/properties/${encodeURIComponent(bbl)}`;
  let response: Response;
  try {
    response = await fetch(url, { signal: AbortSignal.timeout(30_000) });
  } catch {
    throw new BffError(503, {
      error: "upstream_unavailable",
      message: "Property API is unreachable",
      kind: "upstream_down",
    });
  }
  if (response.status === 404) {
    throw new BffError(404, {
      error: "not_found",
      message: "No property profile for this BBL",
      kind: "not_found",
    });
  }
  if (response.status === 422) {
    throw new BffError(422, {
      error: "validation_error",
      message: "Property API rejected the request",
      kind: "validation_error",
    });
  }
  if (!response.ok) {
    throw new BffError(503, {
      error: "upstream_unavailable",
      message: "Property API could not return a profile",
      kind: "upstream_down",
    });
  }
  return (await response.json()) as PropertyProfile;
}

export type GetPropertyOptions = {
  refresh?: boolean;
};

export async function getPropertyProfile(
  bbl: string,
  options: GetPropertyOptions = {},
): Promise<ShapedPropertyProfile> {
  if (options.refresh) {
    invalidateProfileCache(bbl);
  }
  const cached = cachedProfileSnapshot(bbl);
  if (cached && !options.refresh) {
    return cached;
  }
  return coalesce(`property:${bbl}`, async () => {
    const again = cachedProfileSnapshot(bbl);
    if (again && !options.refresh) {
      return again;
    }
    const profile = await fetchProperty(bbl);
    const shaped = shapeProfile(profile);
    cacheProfile(bbl, shaped);
    return shaped;
  });
}

export async function proxyPythonSearch(q: string, limit: number): Promise<components["schemas"]["SearchResult"][]> {
  const url = new URL(`${config.apiBaseUrl}/search`);
  url.searchParams.set("q", q);
  url.searchParams.set("limit", String(limit));
  try {
    const response = await fetch(url, { signal: AbortSignal.timeout(15_000) });
    if (!response.ok) {
      throw new Error(`status ${response.status}`);
    }
    const body = (await response.json()) as components["schemas"]["SearchResponse"];
    return body.results;
  } catch {
    throw new BffError(502, {
      error: "upstream_unavailable",
      message: "Address search is unavailable",
      kind: "upstream_down",
    });
  }
}