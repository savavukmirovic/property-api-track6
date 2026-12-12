"use client";

import { DataPanel } from "@property/ui";
import type { ReactNode } from "react";

import { PublishedReportView } from "./PublishedReportView";
import { ReviewerTools } from "./ReviewerTools";
import { actionErrorText, toPublishedState, toReviewerView } from "./state";
import type { Published } from "./state";
import { useCorrectiveActions } from "./useCorrectiveActions";
import styles from "./correctiveActions.module.css";

const CAVEAT =
  "Drafted by a local model from the cached violations and the NYC code corpus, then approved by a person.";

const renderPublished = (published: Published): ReactNode => <PublishedReportView published={published} />;

/**
 * Corrective actions on the property profile. Everyone sees the approved report; the
 * reviewer also sees Generate, its progress and the review form. The role comes from the
 * BFF: this only chooses what to show with the answer it returns.
 */
export function CorrectiveActionsPanel({ bbl }: { bbl: string }): ReactNode {
  const { query, generate, review } = useCorrectiveActions(bbl);
  const state = toPublishedState(query, () => void query.refetch());
  const reviewer = toReviewerView(query.data);
  return (
    <div className={styles["stack"]}>
      <DataPanel
        title="Corrective actions"
        source="Local model · NYC code"
        state={state}
        renderData={renderPublished}
        caveat={CAVEAT}
      />
      {reviewer && (
        <ReviewerTools
          view={reviewer}
          generating={generate.isPending}
          generateError={generate.isError ? actionErrorText(generate.error) : null}
          onGenerate={() => generate.mutate()}
          reviewing={review.isPending}
          reviewError={review.isError ? actionErrorText(review.error) : null}
          onReview={(reportId, body) => review.mutate({ reportId, body })}
        />
      )}
    </div>
  );
}
