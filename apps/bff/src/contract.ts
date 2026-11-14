import type { components } from "@property/shared";

import type { FreshnessVerdict, PanelFreshness } from "./freshness.js";

export type PropertyProfile = components["schemas"]["PropertyProfile"];

export type PanelKey = "ownership" | "zoning" | "sales" | "permits" | "violations";

export type PanelMeta = PanelFreshness & {
  /** When the upstream section is null because the source failed. */
  unavailable: boolean;
  /** Positive count when data loaded; 0 when empty; null when unavailable. */
  recordCount: number | null;
};

export type ShapedPropertyProfile = PropertyProfile & {
  panels: Record<PanelKey, PanelMeta>;
  coverageCaveats: readonly string[];
  /** ISO timestamp when the BFF composed this payload. */
  composedAt: string;
  /** Present when some panels loaded but others did not. */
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

export type LoginResponse = {
  accessToken: string;
  expiresIn: number;
  user: AuthUser;
};

export type RefreshResponse = LoginResponse;

export type FreshnessVerdictExport = FreshnessVerdict;