"use client";

import { Panel } from "./Panel";
import styles from "./PanelPattern.module.css";

export function PanelPattern(): React.ReactElement {
  return (
    <div className={styles.list}>
      <Panel
        title="Ownership"
        source="PLUTO"
        state={{ status: "loaded", asOf: "12 Aug 2026", children: "Example record" }}
      />
      <Panel title="Sale history" source="ACRIS" state={{ status: "empty" }} />
      <Panel
        title="Permits"
        source="DOB BIS"
        state={{ status: "stale", asOf: "Feb 2025", children: "Example permit" }}
      />
      <Panel
        title="Violations"
        source="HPD"
        state={{ status: "failed", onRetry: () => undefined }}
      />
    </div>
  );
}
