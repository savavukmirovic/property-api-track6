import { describe, expect, it } from "vitest";

import { ApiError } from "@/lib/api";

import {
  DRAFT,
  PUBLIC_APPROVED,
  PUBLIC_NONE,
  PUBLIC_STALE,
  REVIEWER_AWAITING,
  RUN_RUNNING,
  WORKER_READY,
  reviewer,
} from "./fixtures";
import { CORRECTIVE_ACTIONS_KEY, correctiveActionsKey } from "./queryKey";
import {
  FAILED_COPY,
  actionErrorText,
  judgeText,
  toPublishedState,
  toReviewerView,
} from "./state";
import { emptyDraft, reviewProblems, toReviewRequest } from "./reviewDraft";

const retry = (): void => undefined;
const loaded = (data: Parameters<typeof toReviewerView>[0]) => ({
  isPending: false,
  isError: false,
  error: null,
  data,
});

describe("toPublishedState", () => {
  it("is loading while pending", () => {
    expect(toPublishedState({ isPending: true, isError: false, error: null, data: undefined }, retry)).toEqual({
      status: "loading",
    });
  });

  it("is failed, not empty, when the request fails", () => {
    const state = toPublishedState(
      { isPending: false, isError: true, error: new ApiError(503, "down"), data: undefined },
      retry,
    );
    expect(state.status).toBe("failed");
    expect(state.status === "failed" && state.message).toBe(FAILED_COPY);
  });

  it("is empty with the API's notice when nothing is approved", () => {
    const state = toPublishedState(loaded(PUBLIC_NONE), retry);
    expect(state).toEqual({ status: "empty", asOf: null, message: PUBLIC_NONE.notice });
  });

  it("is loaded as of the approval when current", () => {
    const state = toPublishedState(loaded(PUBLIC_APPROVED), retry);
    expect(state.status).toBe("loaded");
    expect(state.status === "loaded" && state.asOf).toBe("2026-11-30T12:00:00Z");
  });

  it("is stale with the server's reasons in words", () => {
    const state = toPublishedState(loaded(PUBLIC_STALE), retry);
    expect(state.status).toBe("stale");
    expect(state.status === "stale" && state.lagLabel).toContain("new violations");
  });

  it("shows only the published report to a reviewer, never the draft", () => {
    const state = toPublishedState(loaded(REVIEWER_AWAITING), retry);
    expect(state.status === "loaded" && state.data.report.id).toBe(PUBLIC_APPROVED.report?.id);
    expect(state.status === "loaded" && "working" in state.data).toBe(false);
  });
});

describe("toReviewerView", () => {
  it("is null for a public answer", () => {
    expect(toReviewerView(PUBLIC_APPROVED)).toBeNull();
    expect(toReviewerView(undefined)).toBeNull();
  });

  it("lets a ready worker generate", () => {
    expect(toReviewerView(reviewer())?.gate).toEqual({ enabled: true, note: null });
  });

  it("notes a busy worker but still lets the reviewer queue a draft", () => {
    const view = toReviewerView(reviewer({ worker: { ...WORKER_READY, state: "busy" } }));
    expect(view?.gate.enabled).toBe(true);
    expect(view?.gate.enabled && view.gate.note).toContain("busy");
  });

  it.each([
    ["a run is queued", reviewer({ run: { ...RUN_RUNNING, status: "queued", started_at: null } }), "being generated"],
    ["a run is running", reviewer({ run: RUN_RUNNING }), "being generated"],
    ["a draft awaits review", REVIEWER_AWAITING, "awaits review"],
    ["the worker is offline", reviewer({ worker: { ...WORKER_READY, online: false, state: null } }), "offline"],
    [
      "setup is incomplete",
      reviewer({ worker: { ...WORKER_READY, state: "setup_incomplete", reason: "corpus_incomplete" } }),
      "code corpus is not fully loaded",
    ],
    [
      "setup is incomplete for an unknown reason",
      reviewer({ worker: { ...WORKER_READY, state: "setup_incomplete", reason: "new_code" } }),
      "(new_code)",
    ],
    [
      "nothing is open",
      reviewer({ coverage: { ...PUBLIC_APPROVED.coverage, open_violations: 0 } }),
      "nothing to analyse",
    ],
  ])("blocks Generate with a visible reason when %s", (_label, answer, words) => {
    const view = toReviewerView(answer);
    expect(view?.gate.enabled).toBe(false);
    expect(view?.gate.enabled === false && view.gate.reason).toContain(words);
  });

  it("puts the run's progress first and polls while it is active", () => {
    const view = toReviewerView(reviewer({ run: RUN_RUNNING, working: REVIEWER_AWAITING.working }));
    expect(view?.run).toEqual({ kind: "running", done: 3, total: 8 });
    expect(view?.polling).toBe(true);
    expect(view?.gate.enabled === false && view.gate.reason).toContain("being generated");
  });

  it("says why a run failed and stops polling", () => {
    const view = toReviewerView(
      reviewer({ run: { ...RUN_RUNNING, status: "failed", error: "worker_lost", finished_at: "2026-12-01T10:00:00Z" } }),
    );
    expect(view?.run?.kind).toBe("failed");
    expect(view?.run?.kind === "failed" && view.run.message).toContain("worker stopped");
    expect(view?.polling).toBe(false);
  });

  it("shows nothing for a succeeded run", () => {
    expect(toReviewerView(reviewer({ run: { ...RUN_RUNNING, status: "succeeded" } }))?.run).toBeNull();
  });

  it("lets the reviewer generate again after a rejection", () => {
    const view = toReviewerView(
      reviewer({ working: { report: DRAFT, state: "rejected", freshness: { verdict: "current", reasons: [] } } }),
    );
    expect(view?.gate.enabled).toBe(true);
    expect(view?.working?.state).toBe("rejected");
  });
});

describe("review form", () => {
  const ids = DRAFT.findings.map((finding) => finding.id);

  it("needs a decision on every finding and on the report", () => {
    const problems = reviewProblems(emptyDraft(ids));
    expect(problems).toEqual([
      "Accept or reject every finding (2 left).",
      "Approve or reject the report.",
    ]);
  });

  it("needs criteria for a rejected finding", () => {
    const draft = emptyDraft(ids);
    draft.decision = "approved";
    draft.findings[21] = { decision: "accepted", criteria: [], comment: "" };
    draft.findings[22] = { decision: "rejected", criteria: [], comment: "" };
    expect(reviewProblems(draft)).toEqual([
      "Name at least one criterion for each rejected finding (1 without).",
    ]);
  });

  it("needs a reason to reject a report whose findings are all accepted", () => {
    const draft = emptyDraft(ids);
    draft.decision = "rejected";
    for (const id of ids) {
      draft.findings[id] = { decision: "accepted", criteria: [], comment: "" };
    }
    expect(reviewProblems(draft)).toHaveLength(1);
    draft.comment = "  The draft misses the open class C violation.  ";
    expect(reviewProblems(draft)).toEqual([]);
  });

  it("builds the API request: criteria only on rejections, blank comments as none", () => {
    const draft = emptyDraft(ids);
    draft.decision = "approved";
    draft.findings[21] = { decision: "accepted", criteria: ["R2"], comment: "  " };
    draft.findings[22] = { decision: "rejected", criteria: ["R4", "R1"], comment: " too broad " };
    expect(reviewProblems(draft)).toEqual([]);
    expect(toReviewRequest(draft)).toEqual({
      decision: "approved",
      comment: null,
      findings: [
        { finding_id: 21, decision: "accepted", criteria: [], comment: null },
        { finding_id: 22, decision: "rejected", criteria: ["R1", "R4"], comment: "too broad" },
      ],
    });
  });
});

describe("actionErrorText", () => {
  it("names the API's refusal", () => {
    expect(actionErrorText(new ApiError(409, "x", "conflict", "draft_pending_review"))).toContain("awaits review");
    expect(actionErrorText(new ApiError(422, "x", "validation_error", "nothing_to_analyse"))).toContain(
      "nothing to analyse",
    );
    expect(actionErrorText(new ApiError(409, "A report is already queued", "conflict", "conflict"))).toBe(
      "A report is already queued",
    );
  });

  it("does not show an unknown failure as a refusal", () => {
    expect(actionErrorText(new ApiError(503, "upstream detail", "upstream_unavailable"))).toBe(
      "Corrective actions are unavailable. Try again.",
    );
    expect(actionErrorText(new TypeError("fetch failed"))).toContain("did not reach");
  });
});

describe("correctiveActionsKey", () => {
  it("differs by user and by role, so no answer is shared between them", () => {
    const viewer = { id: "demo", email: "demo@example.com", role: "viewer", displayName: "Demo" } as const;
    const reviewerUser = { ...viewer, id: "reviewer", role: "reviewer" } as const;
    const otherViewer = { ...viewer, id: "someone-else" } as const;
    // The same account with another role (the BFF decides it per session) gets its own entry.
    const demoAsReviewer = { ...viewer, role: "reviewer" } as const;
    const keys = [undefined, viewer, otherViewer, reviewerUser, demoAsReviewer].map((user) =>
      JSON.stringify(correctiveActionsKey("1008370012", user)),
    );
    expect(new Set(keys).size).toBe(5);
    expect(correctiveActionsKey("1008370012", reviewerUser)[0]).toBe(CORRECTIVE_ACTIONS_KEY);
  });
});

describe("judgeText", () => {
  const base = {
    outcome: "judged" as const,
    concerns: [],
    reason: null,
    reason_text: null,
    model: "ollama/qwen3:14b-q4_K_M@sha256:" + "b".repeat(64),
    judge_version: "judge-v1+abc",
  };

  it("names the judge by its tag and says it is advice", () => {
    expect(judgeText(base)).toBe("Second opinion from qwen3:14b-q4_K_M, advice only: no concerns.");
  });

  it("names the criteria the judge flags", () => {
    expect(judgeText({ ...base, concerns: ["R3", "R4"] })).toBe(
      "Second opinion from qwen3:14b-q4_K_M, advice only: may fail R3, R4. Check them before you decide.",
    );
  });

  it("says why there is no advice", () => {
    expect(
      judgeText({
        ...base,
        outcome: "not_judged",
        reason: "budget",
        reason_text: "The judge ran out of time before this finding.",
      }),
    ).toBe("Second opinion from qwen3:14b-q4_K_M, advice only: not given. The judge ran out of time before this finding.");
  });
});
