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

export type Role = "viewer" | "reviewer";

export type AuthUser = {
  id: string;
  email: string;
  /** Decided by the BFF from the session; the UI only chooses what to show with it. */
  role: Role;
  displayName: string;
};

// Corrective actions (Track 6): generated from the API's schema, passed through by the BFF.
type Schemas = components["schemas"];
export type CorrectiveActionsPublic = Schemas["CorrectiveActionsPublic"];
export type CorrectiveActionsReviewer = Schemas["CorrectiveActionsReviewer"];
export type CorrectiveActions = CorrectiveActionsPublic | CorrectiveActionsReviewer;
export type PublishedReport = Schemas["PublishedReport"];
export type PublishedFinding = Schemas["PublishedFinding"];
export type WorkingReport = Schemas["WorkingReport"];
export type CorrectiveActionReport = Schemas["CorrectiveActionReport"];
export type ReportFinding = Schemas["Finding"];
export type FindingJudge = Schemas["FindingJudge"];
export type ReportViolation = Schemas["ReportViolation"];
export type Freshness = Schemas["Freshness"];
export type RunInfo = Schemas["RunInfo"];
export type WorkerInfo = Schemas["WorkerInfo"];
export type Criterion = Schemas["Criterion"];
export type ReviewRequest = Schemas["ReviewRequest"];
export type Review = Schemas["Review"];

export function isReviewerAnswer(answer: CorrectiveActions): answer is CorrectiveActionsReviewer {
  return "worker" in answer;
}