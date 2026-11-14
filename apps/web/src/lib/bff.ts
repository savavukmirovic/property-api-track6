import type { components } from "@property/shared";

export type PropertyProfile = components["schemas"]["PropertyProfile"];

export type PanelKey = "ownership" | "zoning" | "sales" | "permits" | "violations";

export type FreshnessVerdict = "fresh" | "lagging" | "stale";

export type PanelMeta = {
  freshness: FreshnessVerdict;
  asOf: string | null;
  lagLabel: string | null;
  escalated: boolean;
  sourceStatus: components["schemas"]["SourceStatus"];
  unavailable: boolean;
  recordCount: number | null;
};

export type ShapedPropertyProfile = PropertyProfile & {
  panels: Record<PanelKey, PanelMeta>;
  coverageCaveats: readonly string[];
  composedAt: string;
  partial?: boolean;
};

export type BffSearchResult = {
  bbl: string;
  bin: string | null;
  label: string;
  confidence: number;
  matchType: "exact" | "fallback";
  detail: string;
};

export type PropertySummary = {
  bbl: string;
  address: string | null;
  borough: string;
  savedAt: string;
  oldestSourceAsOf: string | null;
};

export type AuthUser = {
  id: string;
  email: string;
};