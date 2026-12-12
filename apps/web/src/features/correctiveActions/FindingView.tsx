import { formatAsOf } from "@property/ui";
import type { ReactNode } from "react";

import type { PublishedFinding, ReportFinding, ReportViolation } from "@/lib/bff";

import { judgeText } from "./state";
import styles from "./correctiveActions.module.css";

const SOURCE_LABEL: Record<ReportViolation["source"], string> = {
  dob_bis: "DOB BIS",
  dob_now: "DOB NOW",
  ecb: "ECB",
  hpd: "HPD",
};

export function violationLabel(violation: ReportViolation): string {
  const kind = violation.violation_class ? ` class ${violation.violation_class}` : "";
  return `${SOURCE_LABEL[violation.source]}${kind} violation ${violation.id}`;
}

function ViolationBlock({ violation }: { violation: ReportViolation }): ReactNode {
  return (
    <dl className={styles["terms"]}>
      <dt>Status</dt>
      <dd>{violation.status ?? "not reported"}</dd>
      <dt>Issued</dt>
      <dd>{violation.issued_on ? formatAsOf(violation.issued_on) : "not reported"}</dd>
      <dt>Record</dt>
      <dd className={styles["quote"]}>{violation.description ?? "No description in the record."}</dd>
    </dl>
  );
}

/**
 * One finding. Evidence and corrective action are model text: shown as plain text, never
 * as markdown or links. The source link is the corpus manifest's URL, set by code.
 * `children` is where the review form adds its choices. The reviewer also sees the judge's
 * advice (a second model's view, by criteria) when one ran; it decides nothing.
 */
export function FindingView({
  finding,
  headingLevel = "h3",
  children,
}: {
  finding: PublishedFinding | ReportFinding;
  headingLevel?: "h3" | "h4";
  children?: ReactNode;
}): ReactNode {
  const Heading = headingLevel;
  const sectionText = "section_text" in finding ? finding.section_text : null;
  // Only the reviewer's answer carries the judge's advice; the public one never does.
  const judge = "judge" in finding ? finding.judge : null;
  return (
    <article className={styles["finding"]} aria-labelledby={`finding-${finding.id}`}>
      <Heading id={`finding-${finding.id}`}>
        {finding.code_section} — {finding.section_title}
      </Heading>
      <p className={styles["small"]}>
        For {violationLabel(finding.violation)}. {finding.match_method_text}
      </p>
      {sectionText !== null && <ViolationBlock violation={finding.violation} />}
      {judge && (
        <p className={styles["small"]} data-judge={judge.outcome}>
          {judgeText(judge)}
        </p>
      )}
      <dl className={styles["terms"]}>
        <dt>Evidence</dt>
        <dd className={styles["quote"]}>“{finding.evidence}”</dd>
        <dt>Corrective action</dt>
        <dd className={styles["quote"]}>{finding.corrective_action}</dd>
        <dt>Source</dt>
        <dd>
          <a href={finding.source_url} rel="noreferrer" target="_blank">
            {finding.edition} edition, page {finding.page}
          </a>{" "}
          (as of {formatAsOf(finding.source_as_of)})
        </dd>
      </dl>
      {sectionText !== null && (
        <details>
          <summary>Text of {finding.code_section}, to check the evidence against</summary>
          <p className={styles["sectionText"]}>{sectionText}</p>
        </details>
      )}
      {children}
    </article>
  );
}
