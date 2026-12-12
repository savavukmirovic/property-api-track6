import type { Criterion, ReviewRequest } from "@/lib/bff";

// The review form's state, checked as the API checks a review (ReviewRequest's validators).

export type FindingChoice = {
  decision: "accepted" | "rejected" | null;
  criteria: Criterion[];
  comment: string;
};

export type ReviewDraft = {
  decision: "approved" | "rejected" | null;
  comment: string;
  findings: Record<number, FindingChoice>;
};

export function emptyDraft(findingIds: readonly number[]): ReviewDraft {
  const findings: Record<number, FindingChoice> = {};
  for (const id of findingIds) {
    findings[id] = { decision: null, criteria: [], comment: "" };
  }
  return { decision: null, comment: "", findings };
}

/** What still stops the review from being sent, as the API would refuse it. Empty: ready. */
export function reviewProblems(draft: ReviewDraft): string[] {
  const problems: string[] = [];
  const choices = Object.entries(draft.findings);
  const undecided = choices.filter(([, choice]) => choice.decision === null).length;
  if (undecided > 0) {
    problems.push(`Accept or reject every finding (${undecided} left).`);
  }
  const withoutCriteria = choices.filter(
    ([, choice]) => choice.decision === "rejected" && choice.criteria.length === 0,
  ).length;
  if (withoutCriteria > 0) {
    problems.push(`Name at least one criterion for each rejected finding (${withoutCriteria} without).`);
  }
  if (draft.decision === null) {
    problems.push("Approve or reject the report.");
  }
  const anyRejected = choices.some(([, choice]) => choice.decision === "rejected");
  if (draft.decision === "rejected" && !anyRejected && !draft.comment.trim()) {
    problems.push("Say why the report is rejected: reject a finding or write a comment.");
  }
  return problems;
}

/** The request body; call only when `reviewProblems` is empty. */
export function toReviewRequest(draft: ReviewDraft): ReviewRequest {
  if (draft.decision === null) {
    throw new Error("the report has no decision");
  }
  return {
    decision: draft.decision,
    comment: draft.comment.trim() || null,
    findings: Object.entries(draft.findings).map(([id, choice]) => {
      if (choice.decision === null) {
        throw new Error(`finding ${id} has no decision`);
      }
      return {
        finding_id: Number(id),
        decision: choice.decision,
        criteria: choice.decision === "rejected" ? [...choice.criteria].sort() : [],
        comment: choice.comment.trim() || null,
      };
    }),
  };
}
