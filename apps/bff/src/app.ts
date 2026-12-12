import { createServer, type IncomingMessage, type Server, type ServerResponse } from "node:http";

import {
  authenticate,
  issueTokens,
  optionalUser,
  requireRole,
  revokeRefreshToken,
  verifyAccess,
  verifyRefresh,
} from "./auth.js";
import { cacheGet, cacheSet, searchCacheKey, searchTtlMs } from "./cache.js";
import { config } from "./config.js";
import type { BffSearchResult } from "./contract.js";
import { getCorrectiveActions, requestRun, submitReview } from "./correctiveActions.js";
import { BffError } from "./errors.js";
import { geosearchAutocomplete, geosearchSearch } from "./geosearch.js";
import { parseQueryBbl } from "./matchType.js";
import {
  NO_STORE,
  clearCookie,
  handleRouteError,
  parseUrl,
  readCookie,
  readJsonBody,
  setCookie,
  writeJson,
} from "./http.js";
import { checkRateLimit } from "./rateLimit.js";
import { getPropertyProfile } from "./upstream.js";
import { addToWatchlist, listWatchlist } from "./watchlist.js";

async function handleSearch(url: URL): Promise<BffSearchResult[]> {
  const q = url.searchParams.get("q")?.trim() ?? "";
  if (q.length < 3) {
    throw new BffError(422, { error: "validation_error", message: "Query must be at least 3 characters" });
  }
  const mode = url.searchParams.get("mode") === "autocomplete" ? "autocomplete" : "search";
  const cacheKey = searchCacheKey(q, mode);
  const cached = cacheGet<BffSearchResult[]>(cacheKey);
  if (cached) {
    return cached;
  }
  let results = mode === "autocomplete" ? await geosearchAutocomplete(q) : await geosearchSearch(q, 5);
  if (results.length === 0 && mode === "search") {
    const queryBbl = parseQueryBbl(q);
    if (queryBbl) {
      results = [
        {
          bbl: queryBbl,
          bin: null,
          label: `BBL ${queryBbl}`,
          confidence: 1,
          matchType: "exact",
          detail: `BBL ${queryBbl}`,
        },
      ];
    }
  }
  cacheSet(cacheKey, results, searchTtlMs());
  return results;
}

function requireAuth(req: IncomingMessage): string {
  const user = verifyAccess(req.headers.authorization);
  return user.id;
}

/**
 * Corrective actions (Track 6). The answer depends on the role, which the BFF checks from
 * the verified session: never cached, never coalesced, `Cache-Control: no-store`.
 */
async function routeCorrectiveActions(req: IncomingMessage, res: ServerResponse, url: URL): Promise<boolean> {
  const view = url.pathname.match(/^\/api\/properties\/(\d{10})\/corrective-actions$/);
  if (req.method === "GET" && view) {
    const user = optionalUser(req.headers.authorization);
    writeJson(res, 200, await getCorrectiveActions(view[1] ?? "", user), NO_STORE);
    return true;
  }
  const runs = url.pathname.match(/^\/api\/properties\/(\d{10})\/corrective-actions\/runs$/);
  if (req.method === "POST" && runs) {
    const user = requireRole(req.headers.authorization, "reviewer");
    writeJson(res, 202, await requestRun(runs[1] ?? "", user), NO_STORE);
    return true;
  }
  const review = url.pathname.match(
    /^\/api\/properties\/(\d{10})\/corrective-actions\/reports\/([1-9]\d{0,17})\/review$/,
  );
  if (req.method === "POST" && review) {
    const user = requireRole(req.headers.authorization, "reviewer");
    const body = await readJsonBody<unknown>(req);
    writeJson(res, 201, await submitReview(review[1] ?? "", review[2] ?? "", user, body), NO_STORE);
    return true;
  }
  return false;
}

async function route(req: IncomingMessage, res: ServerResponse): Promise<void> {
  checkRateLimit(req);
  const url = parseUrl(req);

  if (req.method === "GET" && url.pathname === "/health") {
    writeJson(res, 200, { status: "ok" });
    return;
  }

  if (req.method === "GET" && url.pathname === "/api/search") {
    const results = await handleSearch(url);
    writeJson(res, 200, results);
    return;
  }

  const propertyMatch = url.pathname.match(/^\/api\/properties\/(\d{10})$/);
  if (req.method === "GET" && propertyMatch) {
    const bbl = propertyMatch[1] ?? "";
    const refresh = url.searchParams.get("refresh") === "1";
    const profile = await getPropertyProfile(bbl, { refresh });
    writeJson(res, 200, profile);
    return;
  }

  if (await routeCorrectiveActions(req, res, url)) {
    return;
  }

  if (req.method === "POST" && url.pathname === "/api/auth/login") {
    const body = await readJsonBody<{ email?: string; password?: string }>(req);
    if (!body?.email || !body.password) {
      throw new BffError(422, { error: "validation_error", message: "Email and password are required" });
    }
    const user = await authenticate(body.email, body.password);
    const tokens = issueTokens(user);
    setCookie(res, "refresh_token", tokens.refreshToken, {
      httpOnly: true,
      maxAge: config.refreshTtlSeconds,
      sameSite: "Lax",
    });
    writeJson(res, 200, { accessToken: tokens.accessToken, expiresIn: tokens.expiresIn, user });
    return;
  }

  if (req.method === "POST" && url.pathname === "/api/auth/refresh") {
    const refresh = readCookie(req, "refresh_token");
    const user = verifyRefresh(refresh);
    const tokens = issueTokens(user);
    setCookie(res, "refresh_token", tokens.refreshToken, {
      httpOnly: true,
      maxAge: config.refreshTtlSeconds,
      sameSite: "Lax",
    });
    writeJson(res, 200, { accessToken: tokens.accessToken, expiresIn: tokens.expiresIn, user });
    return;
  }

  if (req.method === "POST" && url.pathname === "/api/auth/logout") {
    const refresh = readCookie(req, "refresh_token");
    if (refresh) {
      revokeRefreshToken(refresh);
    }
    clearCookie(res, "refresh_token");
    writeJson(res, 200, { ok: true });
    return;
  }

  if (req.method === "GET" && url.pathname === "/api/auth/me") {
    const user = verifyAccess(req.headers.authorization);
    writeJson(res, 200, { user });
    return;
  }

  if (req.method === "GET" && url.pathname === "/api/watchlist") {
    const userId = requireAuth(req);
    writeJson(res, 200, await listWatchlist(userId));
    return;
  }

  if (req.method === "POST" && url.pathname === "/api/watchlist") {
    const userId = requireAuth(req);
    const body = await readJsonBody<{ bbl?: string }>(req);
    if (!body?.bbl || !/^\d{10}$/.test(body.bbl)) {
      throw new BffError(422, { error: "validation_error", message: "A 10-digit BBL is required" });
    }
    const profile = await getPropertyProfile(body.bbl);
    writeJson(res, 201, await addToWatchlist(userId, profile));
    return;
  }

  writeJson(res, 404, { error: "not_found", message: "Route not found" });
}

/** The BFF's HTTP server, not yet listening (src/server.ts starts it; tests too). */
export function createBffServer(): Server {
  // A request, headers and body, must arrive within 30 s (Node's default is 5 min): a slow
  // or endless body cannot hold a connection open. Answers may take longer.
  return createServer({ requestTimeout: 30_000, headersTimeout: 20_000 }, (req, res) => {
    void route(req, res).catch((err) => {
      handleRouteError(res, err);
    });
  });
}