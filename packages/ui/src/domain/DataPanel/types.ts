import type { ReactNode } from "react";

/** From the BFF. Never computed in the UI. */
export type FreshnessVerdict = "fresh" | "lagging" | "stale";

/**
 * The five things a data panel can be. `asOf` is an ISO date from the BFF's
 * `sources[]`; emptiness and failure arrive as their own states, never as a
 * zero-length `data`.
 */
export type PanelState<T> =
  | { status: "loading" }
  | { status: "loaded"; data: T; asOf: string }
  | {
      status: "stale";
      data: T;
      asOf: string;
      verdict: Exclude<FreshnessVerdict, "fresh">;
      /** From the BFF, e.g. "lagging 21 mo". */
      lagLabel: string;
    }
  | { status: "empty"; asOf: string | null; message: string }
  | { status: "failed"; message: string; onRetry: () => void };

export type PanelStatus = PanelState<unknown>["status"];

export type DataPanelProps<T> = {
  title: string;
  /** e.g. "ECB · HPD". */
  source: string;
  state: PanelState<T>;
  /** Only called for loaded and stale. */
  renderData: (data: T) => ReactNode;
  /** Coverage caveat, shown for loaded and stale. */
  caveat?: string;
  /** `mobile` collapses the panel to a row. */
  density?: "web" | "mobile";
};
