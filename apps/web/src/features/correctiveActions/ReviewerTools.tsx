"use client";

import { Button, Callout, Card, SectionTitle, formatAsOf } from "@property/ui";
import { useId } from "react";
import type { ReactNode } from "react";

import type { ReviewRequest, WorkingReport } from "@/lib/bff";

import { violationLabel } from "./FindingView";
import { ReviewForm } from "./ReviewForm";
import { freshnessText } from "./state";
import type { ReviewerView, RunLine } from "./state";
import styles from "./correctiveActions.module.css";

function progressText(run: RunLine | null): string {
  if (run?.kind === "queued") {
    return "Draft queued: waiting for the report worker.";
  }
  if (run?.kind === "running") {
    const total = run.total === null ? "" : ` of ${run.total}`;
    return `Generating the draft: ${run.done}${total} violations done.`;
  }
  return "";
}

function WorkingState({ working }: { working: WorkingReport }): ReactNode {
  const review = working.report.review;
  const when = review ? formatAsOf(review.decided_at) : "";
  switch (working.state) {
    case "approved":
      return (
        <Callout variant="success" lead="Newest draft approved.">
          Draft {working.report.id} was approved on {when}; it is the published report above.
        </Callout>
      );
    case "rejected":
      return (
        <Callout variant="info" lead="Newest draft rejected.">
          Draft {working.report.id} was rejected on {when}; nothing of it was published. Generate a new
          draft to try again.
        </Callout>
      );
    case "awaiting_review":
      return null;
  }
}

/** Only for the reviewer: Generate, its progress, and the review of the newest draft. */
export function ReviewerTools(props: {
  view: ReviewerView;
  generating: boolean;
  generateError: string | null;
  onGenerate: () => void;
  reviewing: boolean;
  reviewError: string | null;
  onReview: (reportId: number, body: ReviewRequest) => void;
  /** Added to the title where the tools show more than once (the reference page). */
  context?: string;
}): ReactNode {
  const { view } = props;
  const working = view.working;
  // Unique per instance: the reference page shows these tools more than once.
  const titleId = useId();
  return (
    <Card as="section" aria-labelledby={titleId}>
      <SectionTitle as="h3" id={titleId}>
        Reviewer: corrective-action drafts{props.context ? ` (${props.context})` : ""}
      </SectionTitle>
      <div className={styles["actions"]}>
        <Button
          variant="primary"
          disabled={!view.gate.enabled || props.generating}
          aria-describedby="generate-why"
          onClick={props.onGenerate}
        >
          {props.generating ? "Asking for a draft…" : "Generate draft"}
        </Button>
        <span id="generate-why" className={styles["small"]}>
          {view.gate.enabled ? (view.gate.note ?? "Drafts are generated locally; it can take 15–30 minutes.") : view.gate.reason}
        </span>
      </div>
      {props.generateError && <p role="alert" className={styles["problems"]}>{props.generateError}</p>}
      <p aria-live="polite" className={styles["small"]}>
        {progressText(view.run)}
      </p>
      {view.run?.kind === "failed" && (
        <Callout variant="alert" title="The last draft was not generated">
          {view.run.message}
        </Callout>
      )}
      {working && <WorkingState working={working} />}
      {working?.state === "awaiting_review" && (
        <>
          <p className={styles["small"]}>
            Draft {working.report.id}, generated {formatAsOf(working.report.generated_at)} by{" "}
            {working.report.model}. {working.freshness.verdict === "stale" ? `${freshnessText(working.freshness)}.` : ""}
          </p>
          {working.report.not_analysed.length > 0 && (
            <ul className={styles["small"]}>
              {working.report.not_analysed.map((left) => (
                <li key={`${left.violation.source}-${left.violation.id}`}>
                  {violationLabel(left.violation)}: {left.reason_text}
                </li>
              ))}
            </ul>
          )}
          <ReviewForm
            key={working.report.id}
            report={working.report}
            pending={props.reviewing}
            error={props.reviewError}
            onSubmit={(body) => props.onReview(working.report.id, body)}
          />
        </>
      )}
    </Card>
  );
}
