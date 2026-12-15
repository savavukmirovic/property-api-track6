// Example answers for tests, the /dev/corrective-actions page and the e2e mocks.
// They are made up: no property's real report.
import type {
  CorrectiveActionReport,
  CorrectiveActionsPublic,
  CorrectiveActionsReviewer,
  PublishedReport,
  RunInfo,
  WorkerInfo,
} from "@/lib/bff";

export const EXAMPLE_BBL = "1008370012";

const VIOLATION = {
  source: "hpd",
  id: "17000001",
  status: "open",
  violation_class: "C",
  issued_on: "2026-05-02",
  description: "§ 27-2005 ADM CODE PROPERLY REPAIR THE BROKEN SELF-CLOSING DOOR AT PUBLIC HALL",
} as const;

const FINDING = {
  id: 11,
  violation: VIOLATION,
  code_section: "AC 27-2005",
  section_title: "Duties of owner",
  edition: "2024",
  page: 4,
  evidence: "The owner of a multiple dwelling shall keep the premises in good repair.",
  source_url: "https://example.org/hmc.pdf#page=4",
  source_as_of: "2024-07-01",
  confidence: 1,
  corrective_action: "Repair the self-closing door at the public hall so that it closes and latches.",
  match_method: "declared",
  match_method_text: "The violation names this section.",
} as const;

const LEFT_OUT = {
  violation: { ...VIOLATION, source: "ecb", id: "35000001", violation_class: null },
  reason: "law_not_in_corpus",
  reason_text: "The violation cites a law that is not in the code corpus.",
  detail: null,
} as const;

export const PUBLISHED: PublishedReport = {
  id: 3,
  bbl: EXAMPLE_BBL,
  generated_at: "2026-11-30T10:00:00Z",
  model: "ollama/qwen3.5:9b-q4_K_M@0123456789ab",
  rubric_version: "v1+0123abcd",
  violations_as_of: { hpd: "2026-11-30T09:00:00Z" },
  corpus_version: 1,
  findings: [FINDING],
  not_analysed: [LEFT_OUT],
  review: { decision: "approved", reviewer_display_name: "Example Reviewer", decided_at: "2026-11-30T12:00:00Z" },
};

const NOTHING: CorrectiveActionsPublic = {
  bbl: EXAMPLE_BBL,
  report: null,
  notice: "No corrective-action report has been approved for this property.",
  coverage: { open_violations: 2, approved: 0, rejected_in_review: 0, not_analysed: [] },
  disclosure: null,
  freshness: null,
};

export const PUBLIC_NONE: CorrectiveActionsPublic = NOTHING;

export const PUBLIC_APPROVED: CorrectiveActionsPublic = {
  bbl: EXAMPLE_BBL,
  report: PUBLISHED,
  notice: null,
  coverage: {
    open_violations: 2,
    approved: 1,
    rejected_in_review: 0,
    not_analysed: [{ reason: "law_not_in_corpus", text: LEFT_OUT.reason_text, count: 1 }],
  },
  disclosure: {
    approved_at: "2026-11-30T12:00:00Z",
    model: PUBLISHED.model,
    rubric_version: PUBLISHED.rubric_version,
    corpus_version: 1,
    code_editions: ["NYC Housing Maintenance Code (2024)"],
  },
  freshness: { verdict: "current", reasons: [] },
};

export const PUBLIC_STALE: CorrectiveActionsPublic = {
  ...PUBLIC_APPROVED,
  freshness: { verdict: "stale", reasons: ["new_violations"] },
};

export const DRAFT: CorrectiveActionReport = {
  ...PUBLISHED,
  id: 4,
  generated_at: "2026-12-01T10:00:00Z",
  seed: 4,
  review_status: "draft",
  supersedes_report_id: 3,
  findings: [
    {
      ...FINDING,
      id: 21,
      section_text: "The owner of a multiple dwelling shall keep the premises in good repair. (Example text.)",
      judge: {
        outcome: "judged",
        concerns: [],
        reason: null,
        reason_text: null,
        model: "ollama/qwen3:14b-q4_K_M@sha256:" + "b".repeat(64),
        judge_version: "judge-v1+example",
      },
    },
    {
      ...FINDING,
      id: 22,
      violation: { ...VIOLATION, source: "dob_now", id: "ABC-1", violation_class: null },
      code_section: "AC 28-301.1",
      section_title: "Owner's responsibilities",
      evidence: "All buildings and all parts thereof shall be maintained in a safe condition.",
      match_method: "agent",
      match_method_text: "The model chose this section from the closest matches in the code corpus.",
      confidence: 0.62,
      section_text: "All buildings and all parts thereof shall be maintained in a safe condition. (Example text.)",
      judge: {
        outcome: "judged",
        concerns: ["R3"],
        reason: null,
        reason_text: null,
        model: "ollama/qwen3:14b-q4_K_M@sha256:" + "b".repeat(64),
        judge_version: "judge-v1+example",
      },
    },
  ],
  review: null,
};

export const WORKER_READY: WorkerInfo = {
  online: true,
  state: "ready",
  reason: null,
  heartbeat_at: "2026-12-01T10:00:00Z",
};

export const RUN_RUNNING: RunInfo = {
  id: 9,
  status: "running",
  progress: { done: 3, total: 8 },
  requested_at: "2026-12-01T09:50:00Z",
  started_at: "2026-12-01T09:51:00Z",
  finished_at: null,
  error: null,
};

export function reviewer(overrides: Partial<CorrectiveActionsReviewer> = {}): CorrectiveActionsReviewer {
  return { ...PUBLIC_APPROVED, working: null, run: null, worker: WORKER_READY, ...overrides };
}

export const REVIEWER_AWAITING = reviewer({
  working: { report: DRAFT, state: "awaiting_review", freshness: { verdict: "current", reasons: [] } },
});
