import type { components } from "@property/shared";

import { SOURCE_TTL_MS, cacheDelete, cacheGet, cacheSet } from "./cache.js";
import type { PanelKey, PanelMeta, ShapedPropertyProfile } from "./contract.js";
import { freshnessFromSource, pickSource } from "./freshness.js";

type PropertyProfile = components["schemas"]["PropertyProfile"];

function recordCount(value: unknown[] | null | undefined): number | null {
  if (value === null || value === undefined) {
    return null;
  }
  return value.length;
}

function violationsCount(violations: PropertyProfile["violations"]): number | null {
  const parts = [violations.dob, violations.ecb, violations.hpd];
  if (parts.some((part) => part === null)) {
    return null;
  }
  return (violations.dob?.length ?? 0) + (violations.ecb?.length ?? 0) + (violations.hpd?.length ?? 0);
}

function violationsUnavailable(violations: PropertyProfile["violations"]): boolean {
  return violations.dob === null || violations.ecb === null || violations.hpd === null;
}

function panelMeta(
  sources: PropertyProfile["sources"],
  datasets: components["schemas"]["Dataset"][],
  unavailable: boolean,
  records: number | null,
): PanelMeta {
  const source = pickSource(sources, datasets);
  const freshness = source ? freshnessFromSource(source) : freshnessFromSource({
    dataset: datasets[0] ?? "pluto",
    as_of: null,
    status: unavailable ? "unavailable" : "ok",
  });
  return {
    ...freshness,
    unavailable,
    recordCount: unavailable ? null : records,
  };
}

function cacheSources(bbl: string, profile: PropertyProfile): void {
  for (const source of profile.sources) {
    if (source.status !== "ok") {
      continue;
    }
    const ttl = SOURCE_TTL_MS[source.dataset] ?? 24 * 60 * 60 * 1000;
    cacheSet(`source:${bbl}:${source.dataset}`, source, ttl);
  }
}

function mergeCachedSources(bbl: string, sources: PropertyProfile["sources"]): PropertyProfile["sources"] {
  return sources.map((source) => {
    if (source.status === "ok" && source.as_of) {
      return source;
    }
    const cached = cacheGet<PropertyProfile["sources"][number]>(`source:${bbl}:${source.dataset}`);
    return cached?.status === "ok" && cached.as_of ? cached : source;
  });
}

function coverageCaveats(profile: PropertyProfile): string[] {
  const caveats: string[] = [];
  if (profile.bbl.endsWith("7501")) {
    caveats.push(
      "Condo billing lots (BBL ending 7501) may have incomplete sale history on the billing lot.",
    );
  }
  caveats.push(
    "Co-op transfers are absent from ACRIS, and condo unit sales sit on unit lots. Treat sale history as incomplete.",
  );
  if (profile.borough === "staten_island") {
    caveats.push("Staten Island deeds may be absent; transfer-tax returns are what's available.");
  }
  return caveats;
}

export function shapeProfile(profile: PropertyProfile): ShapedPropertyProfile {
  cacheSources(profile.bbl, profile);
  const sources = mergeCachedSources(profile.bbl, profile.sources);
  const panels: Record<PanelKey, PanelMeta> = {
    ownership: panelMeta(
      sources,
      ["pluto", "acris_parties"],
      profile.ownership === null,
      profile.ownership ? 1 : 0,
    ),
    zoning: panelMeta(
      sources,
      ["pluto"],
      profile.zoning === null,
      profile.zoning ? 1 : 0,
    ),
    sales: panelMeta(
      sources,
      ["acris_master", "acris_legals"],
      profile.sales === null,
      recordCount(profile.sales),
    ),
    permits: panelMeta(
      sources,
      ["dob_permits_bis", "dob_permits_now"],
      profile.permits === null,
      recordCount(profile.permits),
    ),
    violations: panelMeta(
      sources,
      ["dob_violations", "ecb_violations", "hpd_violations"],
      violationsUnavailable(profile.violations),
      violationsCount(profile.violations),
    ),
  };
  const partial = Object.values(panels).some((panel) => panel.unavailable);
  return {
    ...profile,
    panels,
    coverageCaveats: coverageCaveats(profile),
    composedAt: new Date().toISOString(),
    ...(partial ? { partial: true } : {}),
  };
}

export function cachedProfileSnapshot(bbl: string): ShapedPropertyProfile | undefined {
  return cacheGet<ShapedPropertyProfile>(`profile:${bbl}`);
}

export function cacheProfile(bbl: string, profile: ShapedPropertyProfile): void {
  if (profile.partial) {
    return;
  }
  const ttl = Math.min(...Object.values(SOURCE_TTL_MS));
  cacheSet(`profile:${bbl}`, profile, ttl);
}

export function invalidateProfileCache(bbl: string): void {
  cacheDelete(`profile:${bbl}`);
}