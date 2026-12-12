import type { PanelState } from "@property/ui";

import { ApiError } from "@/lib/api";
import { isReviewerAnswer } from "@/lib/bff";
import type {
  CorrectiveActions,
  CorrectiveActionsReviewer,
  FindingJudge,
  Freshness,
  RunInfo,
  WorkingReport,
} from "@/lib/bff";

/** What the public part of the panel shows: the newest approved report, as the API answered it. */
export type Published = Pick<CorrectiveActions, "bbl" | "coverage"> & {
  report: NonNullable<CorrectiveActions["report"]>;
  disclosure: NonNullable<CorrectiveActions["disclosure"]>;
};

type QueryLike = {
  isPending: boolean;
  isError: boolean;
  error: unknown;
  data: CorrectiveActions | undefined;
};

export const FAILED_COPY =
  "We could not load corrective actions. This is not the same as “none” — don’t rely on this section until it loads.";

const FRESHNESS_TEXT: Record<Freshness["reasons"][number], string> = {
  new_violations: "new violations were issued since it was generated",
  violations_closed: "violations it covers have been closed since",
  corpus_changed: "the code corpus has changed since",
  rubric_changed: "the review rubric has changed since",
};

export function freshnessText(freshness: Freshness): string {
  const reasons = freshness.reasons.map((reason) => FRESHNESS_TEXT[reason]);
  return reasons.length > 0 ? `Out of date: ${reasons.join("; ")}` : "Out of date";
}

/** The public part, in the four panel states. Failed is never shown as empty. */
export function toPublishedState(query: QueryLike, onRetry: () => void): PanelState<Published> {
  if (query.isPending) {
    return { status: "loading" };
  }
  if (query.isError || !query.data) {
    return { status: "failed", message: FAILED_COPY, onRetry };
  }
  const answer = query.data;
  if (!answer.report || !answer.disclosure) {
    return {
      status: "empty",
      asOf: null,
      message:
        answer.notice ?? "No corrective-action report has been approved for this property.",
    };
  }
  const data: Published = {
    bbl: answer.bbl,
    coverage: answer.coverage,
    disclosure: answer.disclosure,
    report: answer.report,
  };
  const asOf = answer.disclosure.approved_at;
  if (answer.freshness?.verdict === "stale") {
    return {
      status: "stale",
      data,
      asOf,
      verdict: "stale",
      lagLabel: freshnessText(answer.freshness),
    };
  }
  return { status: "loaded", data, asOf };
}

const SETUP_TEXT: Record<string, string> = {
  api_token_missing: "the worker has no API token (run make env, then restart it)",
  model_missing: "a model is not downloaded yet",
  model_digest_mismatch: "a downloaded model does not match its pinned digest",
  model_not_pinned: "the configured model is not pinned in models.json",
  model_wrong_role: "the configured model is pinned for another role",
  model_not_loaded: "a model is not loaded yet",
  ollama_unreachable: "the model server is not reachable",
  ollama_too_old: "the model server is older than Track 6 needs",
  corpus_incomplete: "the code corpus is not fully loaded",
  heavy_work_running: "the code corpus is being loaded; try again when that is done",
};

/** The judge's tag, from ``ollama/<tag>@sha256:<digest>``. */
function judgeTag(model: string): string {
  return model.replace(/^ollama\//, "").replace(/@.*$/, "");
}

/**
 * The judge's advice on a finding, in one sentence for the reviewer. Advice only: the
 * criteria are codes the API checked, never model text.
 */
export function judgeText(judge: FindingJudge): string {
  const by = `Second opinion from ${judgeTag(judge.model)}, advice only`;
  if (judge.outcome === "not_judged") {
    return `${by}: not given. ${judge.reason_text ?? ""}`.trim();
  }
  if (judge.concerns.length === 0) {
    return `${by}: no concerns.`;
  }
  return `${by}: may fail ${judge.concerns.join(", ")}. Check ${judge.concerns.length === 1 ? "it" : "them"} before you decide.`;
}

export function setupText(reason: string | null): string {
  if (!reason) {
    return "setup is not complete";
  }
  return SETUP_TEXT[reason] ?? `setup is not complete (${reason})`;
}

const RUN_ERROR_TEXT: Record<string, string> = {
  worker_lost:
    "The worker stopped while generating (it was restarted, or the computer slept). Generate a new draft.",
  model_call_failed: "The model did not answer in time. Generate a new draft.",
  nothing_to_analyse: "There were no open violations to analyse when the run started.",
  model_not_pinned: "The configured model is not pinned in models.json.",
};

export function runErrorText(error: string | null): string {
  if (!error) {
    return "The run failed.";
  }
  return RUN_ERROR_TEXT[error] ?? `The run failed (${error}). The worker’s log has the details.`;
}

export type Gate = { enabled: true; note: string | null } | { enabled: false; reason: string };

export type RunLine =
  | { kind: "queued" }
  | { kind: "running"; done: number; total: number | null }
  | { kind: "failed"; message: string };

export type ReviewerView = {
  gate: Gate;
  run: RunLine | null;
  working: WorkingReport | null;
  /** Whether to ask again every few seconds: a run is queued or running. */
  polling: boolean;
};

export function isActive(run: RunInfo | null): boolean {
  return run?.status === "queued" || run?.status === "running";
}

function runLine(run: RunInfo | null): RunLine | null {
  if (run?.status === "queued") {
    return { kind: "queued" };
  }
  if (run?.status === "running") {
    return { kind: "running", done: run.progress.done, total: run.progress.total };
  }
  if (run?.status === "failed") {
    return { kind: "failed", message: runErrorText(run.error) };
  }
  return null;
}

/** Why Generate is off, in the order a reviewer can act on it; the API refuses the same cases. */
function gate(answer: CorrectiveActionsReviewer): Gate {
  if (isActive(answer.run)) {
    return { enabled: false, reason: "A draft is being generated." };
  }
  if (answer.working?.state === "awaiting_review") {
    return { enabled: false, reason: "The newest draft awaits review: approve or reject it first." };
  }
  if (!answer.worker.online) {
    return {
      enabled: false,
      reason: "The report worker is offline, so no draft can be generated. It starts with docker compose up.",
    };
  }
  if (answer.worker.state === "setup_incomplete") {
    return { enabled: false, reason: `The report worker cannot run yet: ${setupText(answer.worker.reason)}.` };
  }
  if (answer.coverage.open_violations === 0) {
    return {
      enabled: false,
      reason: "No open violations are cached for this property, so there is nothing to analyse.",
    };
  }
  const note =
    answer.worker.state === "busy" ? "The worker is busy with another property; this draft will wait its turn." : null;
  return { enabled: true, note };
}

/** The reviewer's part; null for anyone else, whatever the answer holds. */
export function toReviewerView(answer: CorrectiveActions | undefined): ReviewerView | null {
  if (!answer || !isReviewerAnswer(answer)) {
    return null;
  }
  return {
    gate: gate(answer),
    run: runLine(answer.run),
    working: answer.working,
    polling: isActive(answer.run),
  };
}

/** A failed Generate or review, in words; the API's code decides, its message is the fallback. */
export function actionErrorText(error: unknown): string {
  if (!(error instanceof ApiError)) {
    return "The request did not reach the server. Try again.";
  }
  switch (error.code) {
    case "draft_pending_review":
      return "The newest draft awaits review: approve or reject it first.";
    case "nothing_to_analyse":
      return "No open violations are cached for this property, so there is nothing to analyse.";
    case "conflict":
      return error.message;
    case "forbidden":
      return "Only a reviewer can do this. Sign in as the reviewer.";
    case "unauthorized":
      return "Your session has ended. Sign in again.";
    default:
      return error.status === 404 ? error.message : "Corrective actions are unavailable. Try again.";
  }
}
