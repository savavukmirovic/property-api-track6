"use client";

import { DataPanel, SectionTitle } from "@property/ui";
import type { ReactNode } from "react";

import type { CorrectiveActions, Freshness } from "@/lib/bff";

import { DRAFT, PUBLIC_APPROVED, PUBLIC_NONE, PUBLIC_STALE, REVIEWER_AWAITING, RUN_RUNNING, WORKER_READY, reviewer } from "./fixtures";
import { PublishedReportView } from "./PublishedReportView";
import { ReviewerTools } from "./ReviewerTools";
import { toPublishedState, toReviewerView } from "./state";
import styles from "./correctiveActions.module.css";

const ignore = (): void => undefined;
const current: Freshness = { verdict: "current", reasons: [] };

type Example = { title: string; answer: CorrectiveActions | undefined; failed?: boolean };

/** Every state of the panel, from made-up answers. Reference only: not a property. */
const EXAMPLES: Example[] = [
  { title: "Loading", answer: undefined },
  { title: "Failed (not the same as none)", answer: undefined, failed: true },
  { title: "Nothing approved yet", answer: PUBLIC_NONE },
  { title: "Approved", answer: PUBLIC_APPROVED },
  { title: "Approved, out of date", answer: PUBLIC_STALE },
  { title: "Reviewer: ready to generate", answer: reviewer() },
  { title: "Reviewer: queued", answer: reviewer({ run: { ...RUN_RUNNING, status: "queued", started_at: null } }) },
  { title: "Reviewer: running", answer: reviewer({ run: RUN_RUNNING }) },
  {
    title: "Reviewer: run failed",
    answer: reviewer({ run: { ...RUN_RUNNING, status: "failed", error: "worker_lost" } }),
  },
  { title: "Reviewer: awaiting review", answer: REVIEWER_AWAITING },
  {
    title: "Reviewer: rejected",
    answer: reviewer({
      working: { report: { ...DRAFT, review: { decision: "rejected", reviewer_display_name: "Example Reviewer", decided_at: "2026-12-01T12:00:00Z", comment: null, findings: [] } }, state: "rejected", freshness: current },
    }),
  },
  { title: "Reviewer: worker offline", answer: reviewer({ worker: { ...WORKER_READY, online: false, state: null } }) },
  {
    title: "Reviewer: setup incomplete",
    answer: reviewer({ worker: { ...WORKER_READY, state: "setup_incomplete", reason: "model_missing" } }),
  },
  {
    title: "Reviewer: nothing to analyse",
    answer: reviewer({ coverage: { ...PUBLIC_APPROVED.coverage, open_violations: 0 } }),
  },
];

// Each example's panel and reviewer tools get their own name: one page with many landmarks
// named alike fails axe's landmark-unique rule. The profile has one of each.
function ExampleView({ example, index }: { example: Example; index: number }): ReactNode {
  const query = {
    isPending: !example.answer && !example.failed,
    isError: Boolean(example.failed),
    error: null,
    data: example.answer,
  };
  const view = toReviewerView(example.answer);
  return (
    <div className={styles["stack"]}>
      <DataPanel
        title={`Corrective actions (example ${index + 1})`}
        source="Local model · NYC code"
        state={toPublishedState(query, ignore)}
        renderData={(published) => <PublishedReportView published={published} />}
      />
      {view && (
        <ReviewerTools view={view} generating={false} generateError={null} onGenerate={ignore}
          reviewing={false} reviewError={null} onReview={ignore}
          context={`example ${index + 1}`} />
      )}
    </div>
  );
}

export function CorrectiveActionsPattern(): ReactNode {
  return (
    <div className={styles["stack"]}>
      {EXAMPLES.map((example, index) => (
        <section key={example.title} aria-labelledby={`example-${index}`} data-example={example.title}>
          <SectionTitle as="h2" id={`example-${index}`}>{example.title}</SectionTitle>
          <ExampleView example={example} index={index} />
        </section>
      ))}
    </div>
  );
}
