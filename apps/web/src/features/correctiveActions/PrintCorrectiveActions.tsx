"use client";

import { FreshnessBadge, SectionTitle, formatAsOf } from "@property/ui";
import type { ReactNode } from "react";

import styles from "@/features/property/report.module.css";

import { violationLabel } from "./FindingView";
import { toPublishedState, toReviewerView } from "./state";
import { useCorrectiveActions } from "./useCorrectiveActions";

/**
 * Corrective actions on the printed report: the approved report only, whoever prints it.
 * A reviewer's draft is never printed; the page says when one is left out.
 */
export function PrintCorrectiveActions({ bbl }: { bbl: string }): ReactNode {
  const { query } = useCorrectiveActions(bbl);
  const state = toPublishedState(query, () => void query.refetch());
  const draft = toReviewerView(query.data)?.working;
  return (
    <section className={styles["section"]} aria-labelledby="print-corrective-actions">
      <div className={styles["sectionHead"]}>
        <SectionTitle id="print-corrective-actions">Corrective actions</SectionTitle>
        {state.status === "loaded" && (
          <FreshnessBadge status="loaded" label={`approved ${formatAsOf(state.asOf)}`} />
        )}
        {state.status === "stale" && <FreshnessBadge status="stale" label={state.lagLabel} />}
        {state.status === "failed" && <FreshnessBadge status="failed" label="could not load" />}
      </div>
      {state.status === "loading" && <p>Loading corrective actions…</p>}
      {state.status === "failed" && <p className={styles["failed"]}>Not available — {state.message}</p>}
      {state.status === "empty" && <p>{state.message}</p>}
      {(state.status === "loaded" || state.status === "stale") && (
        <ul className={styles["claims"]}>
          {state.data.report.findings.map((finding) => (
            <li key={finding.id}>
              {violationLabel(finding.violation)}: {finding.corrective_action} — {finding.code_section} (
              {finding.edition} edition, page {finding.page}), quoting “{finding.evidence}”
            </li>
          ))}
          <li>
            Approved by {state.data.report.review.reviewer_display_name}; drafted by a local model (
            {state.data.disclosure.model}). Not legal advice.
          </li>
        </ul>
      )}
      <p>
        Only an approved report is printed.
        {draft?.state === "awaiting_review"
          ? ` A newer draft (${draft.report.id}) awaits review and is not included.`
          : ""}
      </p>
    </section>
  );
}
