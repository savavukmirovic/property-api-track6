import type {
  AuthUser,
  BffSearchResult,
  CorrectiveActions,
  PropertySummary,
  Review,
  ReviewRequest,
  RunInfo,
  ShapedPropertyProfile,
} from "./bff";

export class ApiError extends Error {
  readonly status: number;
  readonly kind?: string;
  /** The BFF's error code, e.g. draft_pending_review. */
  readonly code?: string;

  constructor(status: number, message: string, kind?: string, code?: string) {
    super(message);
    this.status = status;
    this.kind = kind;
    this.code = code;
  }
}

async function errorFromResponse(response: Response, fallback: string): Promise<ApiError> {
  try {
    const body = (await response.json()) as { message?: string; kind?: string; error?: string };
    return new ApiError(response.status, body.message ?? fallback, body.kind, body.error);
  } catch {
    return new ApiError(response.status, fallback);
  }
}

let accessToken: string | undefined;
let refreshPromise: Promise<string | undefined> | undefined;

export function setAccessToken(token: string | undefined): void {
  accessToken = token;
}

export function getAccessToken(): string | undefined {
  return accessToken;
}

async function refreshAccessToken(): Promise<string | undefined> {
  if (!refreshPromise) {
    refreshPromise = (async () => {
      const response = await fetch("/api/auth/refresh", { method: "POST", credentials: "include" });
      if (!response.ok) {
        setAccessToken(undefined);
        return undefined;
      }
      const body = (await response.json()) as { accessToken: string };
      setAccessToken(body.accessToken);
      return body.accessToken;
    })().finally(() => {
      refreshPromise = undefined;
    });
  }
  return refreshPromise;
}

async function apiFetch(path: string, init: RequestInit = {}, retry = true): Promise<Response> {
  const headers = new Headers(init.headers);
  if (accessToken) {
    headers.set("Authorization", `Bearer ${accessToken}`);
  }
  const response = await fetch(path, { ...init, headers, credentials: "include" });
  if (response.status === 401 && retry) {
    const next = await refreshAccessToken();
    if (next) {
      return apiFetch(path, init, false);
    }
  }
  return response;
}

export async function searchAddresses(
  q: string,
  mode: "autocomplete" | "search",
  signal?: AbortSignal,
): Promise<BffSearchResult[]> {
  const url = new URL("/api/search", window.location.origin);
  url.searchParams.set("q", q);
  url.searchParams.set("mode", mode);
  const response = await apiFetch(url.pathname + url.search, { signal });
  if (!response.ok) {
    throw await errorFromResponse(response, "Search failed");
  }
  return (await response.json()) as BffSearchResult[];
}

export async function fetchProperty(
  bbl: string,
  signal?: AbortSignal,
  options?: { refresh?: boolean },
): Promise<ShapedPropertyProfile> {
  const path =
    options?.refresh === true ? `/api/properties/${bbl}?refresh=1` : `/api/properties/${bbl}`;
  const response = await apiFetch(path, { signal });
  if (!response.ok) {
    throw await errorFromResponse(response, "Profile failed");
  }
  return (await response.json()) as ShapedPropertyProfile;
}

export async function login(email: string, password: string): Promise<{ user: AuthUser; accessToken: string }> {
  const response = await fetch("/api/auth/login", {
    method: "POST",
    headers: { "content-type": "application/json" },
    credentials: "include",
    body: JSON.stringify({ email, password }),
  });
  if (!response.ok) {
    throw new ApiError(response.status, "Login failed");
  }
  const body = (await response.json()) as { accessToken: string; user: AuthUser };
  setAccessToken(body.accessToken);
  return body;
}

export async function restoreSession(): Promise<AuthUser | undefined> {
  const token = await refreshAccessToken();
  if (!token) {
    return undefined;
  }
  const response = await apiFetch("/api/auth/me");
  if (!response.ok) {
    setAccessToken(undefined);
    return undefined;
  }
  const body = (await response.json()) as { user: AuthUser };
  return body.user;
}

export async function logout(): Promise<void> {
  await fetch("/api/auth/logout", { method: "POST", credentials: "include" });
  setAccessToken(undefined);
}

export async function fetchWatchlist(): Promise<PropertySummary[]> {
  const response = await apiFetch("/api/watchlist");
  if (!response.ok) {
    throw new ApiError(response.status, "Watchlist failed");
  }
  return (await response.json()) as PropertySummary[];
}

export async function saveWatchlist(bbl: string): Promise<PropertySummary> {
  const response = await apiFetch("/api/watchlist", {
    method: "POST",
    headers: { "content-type": "application/json" },
    body: JSON.stringify({ bbl }),
  });
  if (!response.ok) {
    throw new ApiError(response.status, "Save failed");
  }
  return (await response.json()) as PropertySummary;
}

function correctiveActionsPath(bbl: string): string {
  return `/api/properties/${encodeURIComponent(bbl)}/corrective-actions`;
}

export async function fetchCorrectiveActions(bbl: string, signal?: AbortSignal): Promise<CorrectiveActions> {
  const response = await apiFetch(correctiveActionsPath(bbl), { signal, cache: "no-store" });
  if (!response.ok) {
    throw await errorFromResponse(response, "Corrective actions failed");
  }
  return (await response.json()) as CorrectiveActions;
}

export async function requestDraft(bbl: string): Promise<RunInfo> {
  const response = await apiFetch(`${correctiveActionsPath(bbl)}/runs`, { method: "POST" });
  if (!response.ok) {
    throw await errorFromResponse(response, "Could not ask for a draft");
  }
  return (await response.json()) as RunInfo;
}

export async function submitReview(bbl: string, reportId: number, review: ReviewRequest): Promise<Review> {
  const response = await apiFetch(`${correctiveActionsPath(bbl)}/reports/${reportId}/review`, {
    method: "POST",
    headers: { "content-type": "application/json" },
    body: JSON.stringify(review),
  });
  if (!response.ok) {
    throw await errorFromResponse(response, "The review was not saved");
  }
  return (await response.json()) as Review;
}
