"use client";

import { DataPanel, KeyValueList, PanelGrid } from "@property/ui";
import type { KeyValueItem, PanelState } from "@property/ui";

type Rows = readonly KeyValueItem[];

const EXAMPLE: Rows = [{ term: "Record", value: "Example record" }];

const retry = (): void => undefined;

const PANELS: { title: string; source: string; state: PanelState<Rows>; caveat?: string }[] = [
  {
    title: "Ownership",
    source: "PLUTO",
    state: { status: "loaded", data: EXAMPLE, asOf: "2026-08-12" },
  },
  {
    title: "Zoning",
    source: "PLUTO",
    state: { status: "loading" },
  },
  {
    title: "Sale history",
    source: "ACRIS",
    state: {
      status: "empty",
      asOf: "2026-08-12",
      message: "No sales on record for this BBL. Checked against ACRIS as of 12 Aug 2026.",
    },
  },
  {
    title: "Permits",
    source: "DOB BIS",
    state: {
      status: "stale",
      data: EXAMPLE,
      asOf: "2025-02-01",
      verdict: "stale",
      lagLabel: "lagging 21 mo",
    },
  },
  {
    title: "Violations",
    source: "HPD",
    state: {
      status: "failed",
      message:
        "We could not load violations. This is not the same as “no violations” — don’t rely on this section until it loads.",
      onRetry: retry,
    },
  },
];

const renderRows = (rows: Rows): React.ReactNode => <KeyValueList items={rows} />;

export function PanelPattern(): React.ReactElement {
  return (
    <PanelGrid>
      {PANELS.map((panel) => (
        <DataPanel
          key={panel.title}
          title={panel.title}
          source={panel.source}
          state={panel.state}
          renderData={renderRows}
        />
      ))}
    </PanelGrid>
  );
}
