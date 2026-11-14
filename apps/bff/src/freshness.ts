import type { components } from "@property/shared";

type SourceInfo = components["schemas"]["SourceInfo"];
type Dataset = components["schemas"]["Dataset"];

export type FreshnessVerdict = "fresh" | "lagging" | "stale";

export type PanelFreshness = {
  freshness: FreshnessVerdict;
  asOf: string | null;
  lagLabel: string | null;
  escalated: boolean;
  sourceStatus: components["schemas"]["SourceStatus"];
};

const FRESH_DAYS: Partial<Record<Dataset, number>> = {
  pluto: 120,
  acris_master: 60,
  acris_legals: 60,
  dob_permits_bis: 3,
  dob_permits_now: 3,
  dob_violations: 3,
  ecb_violations: 3,
  hpd_violations: 3,
};

function monthsBetween(from: Date, to: Date): number {
  const years = to.getUTCFullYear() - from.getUTCFullYear();
  const months = to.getUTCMonth() - from.getUTCMonth();
  return years * 12 + months;
}

export function freshnessFromSource(source: SourceInfo, now = new Date()): PanelFreshness {
  if (source.status === "unavailable") {
    return {
      freshness: "stale",
      asOf: source.as_of,
      lagLabel: null,
      escalated: true,
      sourceStatus: source.status,
    };
  }
  if (!source.as_of) {
    return {
      freshness: "fresh",
      asOf: null,
      lagLabel: null,
      escalated: false,
      sourceStatus: source.status,
    };
  }
  const asOf = new Date(`${source.as_of}T00:00:00.000Z`);
  const ageDays = Math.floor((now.getTime() - asOf.getTime()) / (24 * 60 * 60 * 1000));
  const freshDays = FRESH_DAYS[source.dataset] ?? 14;
  if (ageDays <= freshDays) {
    return {
      freshness: "fresh",
      asOf: source.as_of,
      lagLabel: null,
      escalated: false,
      sourceStatus: source.status,
    };
  }
  const lagMonths = Math.max(1, monthsBetween(asOf, now));
  const lagLabel = `lagging ${lagMonths} mo`;
  const escalated = lagMonths >= 14;
  return {
    freshness: escalated ? "stale" : "lagging",
    asOf: source.as_of,
    lagLabel,
    escalated,
    sourceStatus: source.status,
  };
}

export function pickSource(
  sources: readonly SourceInfo[],
  datasets: readonly Dataset[],
): SourceInfo | undefined {
  for (const dataset of datasets) {
    const match = sources.find((entry) => entry.dataset === dataset);
    if (match) {
      return match;
    }
  }
  return undefined;
}