"use client";

import { Button } from "@property/ui";
import type { ReactNode } from "react";
import { useState } from "react";

import type { CorrectiveActionReport, Criterion } from "@/lib/bff";

import { FindingView } from "./FindingView";
import { emptyDraft, reviewProblems, toReviewRequest } from "./reviewDraft";
import type { FindingChoice, ReviewDraft } from "./reviewDraft";
import type { ReviewRequest } from "@/lib/bff";
import styles from "./correctiveActions.module.css";

/** The rubric's criteria (docs/track6/rubric-v1.md), as a reviewer reads them. */
const CRITERIA: { id: Criterion; text: string }[] = [
  { id: "R1", text: "R1 — the cited section applies to the violation" },
  { id: "R2", text: "R2 — the evidence is a verbatim quote that supports R1" },
  { id: "R3", text: "R3 — the action is concrete and within what the section requires" },
  { id: "R4", text: "R4 — nothing goes beyond the section and the violation record" },
];

function Radio(props: {
  name: string;
  value: string;
  checked: boolean;
  onChange: () => void;
  children: ReactNode;
}): ReactNode {
  return (
    <label className={styles["choice"]}>
      <input type="radio" name={props.name} value={props.value} checked={props.checked} onChange={props.onChange} />
      {props.children}
    </label>
  );
}

function FindingChoices(props: {
  id: number;
  choice: FindingChoice;
  onChange: (choice: FindingChoice) => void;
}): ReactNode {
  const { id, choice, onChange } = props;
  const toggle = (criterion: Criterion): void => {
    const criteria = choice.criteria.includes(criterion)
      ? choice.criteria.filter((c) => c !== criterion)
      : [...choice.criteria, criterion];
    onChange({ ...choice, criteria });
  };
  return (
    <fieldset className={styles["fieldset"]}>
      <legend className={styles["legend"]}>Your decision on this finding</legend>
      <div className={styles["choices"]}>
        <Radio name={`finding-${id}`} value="accepted" checked={choice.decision === "accepted"}
          onChange={() => onChange({ ...choice, decision: "accepted", criteria: [] })}>Accept</Radio>
        <Radio name={`finding-${id}`} value="rejected" checked={choice.decision === "rejected"}
          onChange={() => onChange({ ...choice, decision: "rejected" })}>Reject</Radio>
      </div>
      {choice.decision === "rejected" && (
        <fieldset className={styles["fieldset"]}>
          <legend className={styles["small"]}>Which criteria does it fail? At least one.</legend>
          {CRITERIA.map((criterion) => (
            <label key={criterion.id} className={styles["choice"]}>
              <input type="checkbox" checked={choice.criteria.includes(criterion.id)} onChange={() => toggle(criterion.id)} />
              {criterion.text}
            </label>
          ))}
        </fieldset>
      )}
      <label className={styles["small"]} htmlFor={`finding-${id}-comment`}>Comment (optional)</label>
      <textarea id={`finding-${id}-comment`} className={styles["textarea"]} maxLength={2000} value={choice.comment}
        onChange={(event) => onChange({ ...choice, comment: event.target.value })} />
    </fieldset>
  );
}

/**
 * One review of the whole draft, sent at once. The reviewer accepts or rejects; the text is
 * never edited here: a finding that reads wrong is rejected, and a new draft generated.
 */
export function ReviewForm(props: {
  report: CorrectiveActionReport;
  pending: boolean;
  error: string | null;
  onSubmit: (body: ReviewRequest) => void;
}): ReactNode {
  const { report, pending, error, onSubmit } = props;
  const [draft, setDraft] = useState<ReviewDraft>(() => emptyDraft(report.findings.map((f) => f.id)));
  const [tried, setTried] = useState(false);
  const problems = reviewProblems(draft);
  const setFinding = (id: number, choice: FindingChoice): void =>
    setDraft((current) => ({ ...current, findings: { ...current.findings, [id]: choice } }));
  const submit = (event: React.FormEvent): void => {
    event.preventDefault();
    setTried(true);
    if (problems.length === 0) {
      onSubmit(toReviewRequest(draft));
    }
  };
  const fallback = { decision: null, criteria: [], comment: "" } satisfies FindingChoice;
  return (
    <form className={styles["stack"]} onSubmit={submit} aria-label={`Review of draft ${report.id}`}>
      <ul className={styles["list"]}>
        {report.findings.map((finding) => (
          <li key={finding.id}>
            <FindingView finding={finding} headingLevel="h4">
              <FindingChoices id={finding.id} choice={draft.findings[finding.id] ?? fallback}
                onChange={(choice) => setFinding(finding.id, choice)} />
            </FindingView>
          </li>
        ))}
      </ul>
      <fieldset className={styles["fieldset"]}>
        <legend className={styles["legend"]}>The report</legend>
        <div className={styles["choices"]}>
          <Radio name="report-decision" value="approved" checked={draft.decision === "approved"}
            onChange={() => setDraft({ ...draft, decision: "approved" })}>Approve: publish the accepted findings</Radio>
          <Radio name="report-decision" value="rejected" checked={draft.decision === "rejected"}
            onChange={() => setDraft({ ...draft, decision: "rejected" })}>Reject: publish nothing</Radio>
        </div>
        <label className={styles["small"]} htmlFor="report-comment">Comment on the report (optional)</label>
        <textarea id="report-comment" className={styles["textarea"]} maxLength={2000} value={draft.comment}
          onChange={(event) => setDraft({ ...draft, comment: event.target.value })} />
      </fieldset>
      {tried && problems.length > 0 && (
        <ul role="alert" className={styles["problems"]}>
          {problems.map((problem) => <li key={problem}>{problem}</li>)}
        </ul>
      )}
      {error && <p role="alert" className={styles["problems"]}>{error}</p>}
      <div className={styles["actions"]}>
        <Button type="submit" variant="primary" disabled={pending}>
          {pending ? "Saving the review…" : "Save the review"}
        </Button>
        <span className={styles["small"]}>A review is final: it cannot be changed later.</span>
      </div>
    </form>
  );
}
