import { createServer, type IncomingMessage, type ServerResponse } from "node:http";

import { authenticate, issueTokens, verifyAccess, verifyRefresh } from "./auth.js";
import { cacheGet, cacheSet, searchCacheKey, searchTtlMs } from "./cache.js";
import { config } from "./config.js";
import type { BffSearchResult } from "./contract.js";
import { BffError } from "./errors.js";
import { geosearchAutocomplete } from "./geosearch.js";
import { deriveMatchType, parseQueryBbl } from "./matchType.js";
import {
  clearCookie,
  handleRouteError,
  parseUrl,
  readCookie,
  readJsonBody,
  setCookie,
  writeJson,
} from "./http.js";
import { checkRateLimit } from "./rateLimit.js";
import { getPropertyProfile, proxyPythonSearch } from "./upstream.js";
import { addToWatchlist, listWatchlist } from "./watchlist.js";

function fromPythonResults(
  query: string,
  results: readonly {
    bbl: string;
    bin: string | null;
    label: string;
    confidence: number;
  }[],
): BffSearchResult[] {
  return results.map((result) => {
    const matchType = deriveMatchType(query, result.bbl, result.confidence);
    const detail =
      matchType === "fallback"
        ? `Fallback match — street matched, house number guessed · BBL ${result.bbl}${
            result.bin ? ` · BIN ${result.bin}` : ""
          }`
        : `BBL ${result.bbl}${result.bin ? ` · BIN ${result.bin}` : ""}`;
    return { ...result, matchType, detail };
  });
}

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
  let results =
    mode === "autocomplete"
      ? await geosearchAutocomplete(q)
      : fromPythonResults(q, await proxyPythonSearch(q, 5));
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
    const profile = await getPropertyProfile(bbl);
    writeJson(res, 200, profile);
    return;
  }

  if (req.method === "POST" && url.pathname === "/api/auth/login") {
    const body = await readJsonBody<{ email?: string; password?: string }>(req);
    if (!body?.email || !body.password) {
      throw new BffError(422, { error: "validation_error", message: "Email and password are required" });
    }
    const user = authenticate(body.email, body.password);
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

if (process.env["NODE_ENV"] === "production" && config.authSecret === "dev-only-change-in-production") {
  throw new Error("AUTH_SECRET must be set in production");
}

const server = createServer((req, res) => {
  void route(req, res).catch((err) => {
    handleRouteError(res, err);
  });
});

server.listen(config.port, config.host, () => {
  process.stdout.write(`bff listening on ${config.host}:${config.port}\n`);
});