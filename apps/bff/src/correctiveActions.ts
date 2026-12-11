import type { components } from "@property/shared";

import { config } from "./config.js";
import type { AuthUser } from "./contract.js";
import { BffError } from "./errors.js";

/**
 * Corrective-action reports through the API (Track 6, docs/track6/review.md).
 *
 * - Anyone gets the public answer: the approved report only.
 * - A reviewer gets the reviewer's answer, and can ask for a draft and review one. Only
 *   then does the BFF send the API's internal token, with the reviewer's identity from
 *   the verified session (subject and display name, percent-encoded).
 *
 * The answers depend on who asks, so none is cached or shared between requests.
 */

export type CorrectiveActionsPublic = components["schemas"]["CorrectiveActionsPublic"];
export type CorrectiveActionsReviewer = components["schemas"]["CorrectiveActionsReviewer"];
export type RunInfo = components["schemas"]["RunInfo"];
export type Review = components["schemas"]["Review"];
export type ReviewRequest = components["schemas"]["ReviewRequest"];

type ApiError = { error?: { code?: string; message?: string } };

const UNAVAILABLE = {
  error: "upstream_unavailable",
  message: "Corrective actions are unavailable",
  kind: "upstream_down",
} as const;

function reviewerHeaders(user: AuthUser): Record<string, string> {
  if (!config.internalApiToken) {
    // Without the token the API refuses the reviewer's routes; say so, not "unauthorized".
    throw new BffError(503, { ...UNAVAILABLE, message: "Reviewing is not configured (INTERNAL_API_TOKEN)" });
  }
  return {
    "X-Internal-Token": config.internalApiToken,
    "X-Reviewer-Sub": encodeURIComponent(user.id),
    "X-Reviewer-Name": encodeURIComponent(user.displayName),
  };
}

async function callApi<T>(path: string, init: RequestInit = {}): Promise<T> {
  let response: Response;
  try {
    response = await fetch(`${config.apiBaseUrl}${path}`, {
      ...init,
      signal: AbortSignal.timeout(30_000),
    });
  } catch {
    throw new BffError(503, UNAVAILABLE);
  }
  if (response.ok) {
    return (await response.json()) as T;
  }
  const body = (await response.json().catch(() => ({}))) as ApiError;
  const code = body.error?.code ?? "upstream_unavailable";
  const message = body.error?.message ?? "Corrective actions are unavailable";
  switch (response.status) {
    case 404:
      throw new BffError(404, { error: code, message, kind: "not_found" });
    case 409:
      throw new BffError(409, { error: code, message, kind: "conflict" });
    case 422:
      throw new BffError(422, { error: code, message, kind: "validation_error" });
    default:
      // 401 here means the BFF's own token is wrong: the user cannot fix that.
      throw new BffError(503, UNAVAILABLE);
  }
}

function lot(bbl: string): string {
  return `/properties/${encodeURIComponent(bbl)}/corrective-actions`;
}

export async function getCorrectiveActions(
  bbl: string,
  user: AuthUser | undefined,
): Promise<CorrectiveActionsPublic | CorrectiveActionsReviewer> {
  if (user?.role === "reviewer") {
    return callApi<CorrectiveActionsReviewer>(`${lot(bbl)}/review`, { headers: reviewerHeaders(user) });
  }
  return callApi<CorrectiveActionsPublic>(lot(bbl));
}

export async function requestRun(bbl: string, user: AuthUser): Promise<RunInfo> {
  return callApi<RunInfo>(`${lot(bbl)}/runs`, { method: "POST", headers: reviewerHeaders(user) });
}

export async function submitReview(bbl: string, reportId: string, user: AuthUser, body: unknown): Promise<Review> {
  if (typeof body !== "object" || body === null || Array.isArray(body)) {
    throw new BffError(422, { error: "validation_error", message: "A review is a JSON object", kind: "validation_error" });
  }
  return callApi<Review>(`${lot(bbl)}/reports/${encodeURIComponent(reportId)}/review`, {
    method: "POST",
    headers: { ...reviewerHeaders(user), "content-type": "application/json" },
    body: JSON.stringify(body),
  });
}
