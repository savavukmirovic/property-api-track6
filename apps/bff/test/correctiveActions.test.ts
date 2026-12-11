import assert from "node:assert/strict";
import { createHmac } from "node:crypto";
import { type IncomingMessage, type Server, createServer } from "node:http";
import type { AddressInfo } from "node:net";
import { after, before, beforeEach, test } from "node:test";

import { hashPassword } from "../src/accounts.js";

/**
 * The BFF's corrective-action routes against a stand-in API on loopback, which records
 * what it was asked. The configuration is read from the environment when the app is
 * imported, so it is set first.
 */

const SECRET = "t".repeat(64);
const INTERNAL = "i".repeat(64);
const REVIEWER_EMAIL = "reviewer@example.com";
const REVIEWER_PASSWORD = "correct horse battery staple";
const REVIEWER_NAME = "Jos\u00e9 Reviewer";
const BBL = "1008370012";

type Seen = { method: string; url: string; headers: IncomingMessage["headers"]; body: string };
type Answer = { status: number; body: unknown };

const seen: Seen[] = [];
let answer: Answer = { status: 200, body: { bbl: BBL } };
let api: Server;
let bff: Server;
let base = "";

function listen(server: Server): Promise<string> {
  return new Promise((resolve) => {
    server.listen(0, "127.0.0.1", () => {
      resolve(`http://127.0.0.1:${(server.address() as AddressInfo).port}`);
    });
  });
}

before(async () => {
  api = createServer((req, res) => {
    const chunks: Buffer[] = [];
    req.on("data", (chunk: Buffer) => chunks.push(chunk));
    req.on("end", () => {
      seen.push({
        method: req.method ?? "",
        url: req.url ?? "",
        headers: req.headers,
        body: Buffer.concat(chunks).toString("utf8"),
      });
      res.writeHead(answer.status, { "content-type": "application/json" });
      res.end(JSON.stringify(answer.body));
    });
  });
  const apiUrl = await listen(api);
  Object.assign(process.env, {
    API_BASE_URL: apiUrl,
    AUTH_SECRET: SECRET,
    INTERNAL_API_TOKEN: INTERNAL,
    REVIEWER_EMAIL,
    REVIEWER_NAME,
    REVIEWER_PASSWORD_HASH: hashPassword(REVIEWER_PASSWORD),
    RATE_LIMIT_PER_MINUTE: "10000",
  });
  const { createBffServer } = await import("../src/app.js");
  bff = createBffServer();
  base = await listen(bff);
});

after(() => {
  api.close();
  bff.close();
});

beforeEach(() => {
  seen.length = 0;
  answer = { status: 200, body: { bbl: BBL } };
});

async function login(email: string, password: string): Promise<{ token: string; user: Record<string, unknown> }> {
  const response = await fetch(`${base}/api/auth/login`, {
    method: "POST",
    headers: { "content-type": "application/json" },
    body: JSON.stringify({ email, password }),
  });
  assert.equal(response.status, 200);
  const body = (await response.json()) as { accessToken: string; user: Record<string, unknown> };
  return { token: body.accessToken, user: body.user };
}

const reviewer = async (): Promise<string> => (await login(REVIEWER_EMAIL, REVIEWER_PASSWORD)).token;
const viewer = async (): Promise<string> => (await login("demo@example.com", "demo")).token;

function bearer(token: string | undefined): Record<string, string> {
  return token ? { authorization: `Bearer ${token}` } : {};
}

function forged(payload: Record<string, unknown>, secret: string): string {
  const body = Buffer.from(JSON.stringify(payload)).toString("base64url");
  return `${body}.${createHmac("sha256", secret).update(body).digest("base64url")}`;
}

const VIEW = `/api/properties/${BBL}/corrective-actions`;
const RUNS = `${VIEW}/runs`;
const REVIEW = `${VIEW}/reports/7/review`;

test("signing in says the role, from the BFF's own accounts", async () => {
  assert.equal((await login(REVIEWER_EMAIL, REVIEWER_PASSWORD)).user["role"], "reviewer");
  assert.equal((await login("demo@example.com", "demo")).user["role"], "viewer");
  const wrong = await fetch(`${base}/api/auth/login`, {
    method: "POST",
    headers: { "content-type": "application/json" },
    body: JSON.stringify({ email: REVIEWER_EMAIL, password: "demo" }),
  });
  assert.equal(wrong.status, 401);
});

for (const who of ["anonymous", "viewer"] as const) {
  test(`${who}: the public answer, with no internal token sent and nothing stored`, async () => {
    const token = who === "viewer" ? await viewer() : undefined;
    const response = await fetch(`${base}${VIEW}`, { headers: bearer(token) });

    assert.equal(response.status, 200);
    assert.equal(response.headers.get("cache-control"), "no-store");
    assert.equal(seen.length, 1);
    assert.equal(seen[0]?.url, `/properties/${BBL}/corrective-actions`);
    assert.equal(seen[0]?.headers["x-internal-token"], undefined);
    assert.equal(seen[0]?.headers["x-reviewer-sub"], undefined);
  });
}

test("reviewer: the reviewer's answer, with the token, never coalesced or cached", async () => {
  const token = await reviewer();
  await fetch(`${base}${VIEW}`, { headers: bearer(token) });
  const response = await fetch(`${base}${VIEW}`, { headers: bearer(token) });

  assert.equal(response.status, 200);
  assert.equal(response.headers.get("cache-control"), "no-store");
  assert.equal(seen.length, 2);
  assert.equal(seen[1]?.url, `/properties/${BBL}/corrective-actions/review`);
  assert.equal(seen[1]?.headers["x-internal-token"], INTERNAL);
});

for (const [route, path] of [
  ["asking for a draft", RUNS],
  ["reviewing", REVIEW],
] as const) {
  test(`${route}: anonymous 401, viewer 403, and the API is never asked`, async () => {
    const anonymous = await fetch(`${base}${path}`, { method: "POST", body: "{}" });
    const asViewer = await fetch(`${base}${path}`, { method: "POST", headers: bearer(await viewer()), body: "{}" });

    assert.equal(anonymous.status, 401);
    assert.equal(asViewer.status, 403);
    assert.equal(((await asViewer.json()) as { error: string }).error, "forbidden");
    assert.equal(seen.length, 0);
  });
}

test("a reviewer asks for a draft, signed with the session's subject and name", async () => {
  answer = { status: 202, body: { id: 3, status: "queued" } };

  const response = await fetch(`${base}${RUNS}`, { method: "POST", headers: bearer(await reviewer()) });

  assert.equal(response.status, 202);
  assert.equal(response.headers.get("cache-control"), "no-store");
  assert.deepEqual(await response.json(), { id: 3, status: "queued" });
  const call = seen[0];
  assert.equal(call?.method, "POST");
  assert.equal(call?.url, `/properties/${BBL}/corrective-actions/runs`);
  assert.equal(call?.headers["x-internal-token"], INTERNAL);
  assert.equal(call?.headers["x-reviewer-sub"], "reviewer");
  assert.equal(decodeURIComponent(String(call?.headers["x-reviewer-name"])), REVIEWER_NAME);
});

test("a reviewer's review reaches the API as sent", async () => {
  answer = { status: 201, body: { decision: "approved" } };
  const review = { decision: "approved", findings: [{ finding_id: 1, decision: "accepted" }] };

  const response = await fetch(`${base}${REVIEW}`, {
    method: "POST",
    headers: { ...bearer(await reviewer()), "content-type": "application/json" },
    body: JSON.stringify(review),
  });

  assert.equal(response.status, 201);
  assert.equal(seen[0]?.url, `/properties/${BBL}/corrective-actions/reports/7/review`);
  assert.deepEqual(JSON.parse(seen[0]?.body ?? ""), review);
});

for (const [status, code] of [
  [409, "draft_pending_review"],
  [409, "conflict"],
  [422, "nothing_to_analyse"],
  [404, "not_found"],
] as const) {
  test(`the API's ${status} ${code} reaches the reviewer with its code`, async () => {
    answer = { status, body: { error: { code, message: "said by the API" } } };

    const response = await fetch(`${base}${RUNS}`, { method: "POST", headers: bearer(await reviewer()) });

    assert.equal(response.status, status);
    assert.equal(((await response.json()) as { error: string }).error, code);
  });
}

test("an API that refuses the BFF's token is unavailable, not the reviewer's fault", async () => {
  answer = { status: 401, body: { error: { code: "unauthorized", message: "no" } } };

  const response = await fetch(`${base}${RUNS}`, { method: "POST", headers: bearer(await reviewer()) });

  assert.equal(response.status, 503);
});

test("a forged or foreign token is refused", async () => {
  const exp = Math.floor(Date.now() / 1000) + 600;
  const payload = { sub: "reviewer", email: REVIEWER_EMAIL, typ: "access", exp };
  for (const token of [
    forged(payload, "dev-only-change-in-production"),
    forged({ ...payload, sub: "demo-user" }, SECRET),
    forged({ ...payload, sub: "someone-else" }, SECRET),
    forged({ ...payload, role: "reviewer", sub: "demo-user", email: "demo@example.com" }, "wrong"),
  ]) {
    const response = await fetch(`${base}${RUNS}`, { method: "POST", headers: bearer(token) });
    assert.equal(response.status, 401, token);
  }
  assert.equal(seen.length, 0);
});

test("a role written into a token changes nothing: the account decides", async () => {
  const exp = Math.floor(Date.now() / 1000) + 600;
  const token = forged({ sub: "demo-user", email: "demo@example.com", typ: "access", exp, role: "reviewer" }, SECRET);

  const response = await fetch(`${base}${RUNS}`, { method: "POST", headers: bearer(token) });

  assert.equal(response.status, 403);
  assert.equal(seen.length, 0);
});

test("a body over the limit is refused before it reaches the API", async () => {
  const response = await fetch(`${base}${REVIEW}`, {
    method: "POST",
    headers: { ...bearer(await reviewer()), "content-type": "application/json" },
    body: JSON.stringify({ comment: "x".repeat(70 * 1024) }),
  });

  assert.equal(response.status, 413);
  assert.equal(seen.length, 0);
});

test("a review that is not a JSON object is refused before it reaches the API", async () => {
  const response = await fetch(`${base}${REVIEW}`, {
    method: "POST",
    headers: { ...bearer(await reviewer()), "content-type": "application/json" },
    body: "[1, 2]",
  });

  assert.equal(response.status, 422);
  assert.equal(seen.length, 0);
});

test("a body over the limit is refused when its length is not declared, too", async () => {
  const chunk = new TextEncoder().encode("x".repeat(16 * 1024));
  let sent = 0;
  const body = new ReadableStream<Uint8Array>({
    pull(controller) {
      if (sent >= 5) {
        controller.close();
        return;
      }
      sent += 1;
      controller.enqueue(chunk);
    },
  });

  const response = await fetch(`${base}${REVIEW}`, {
    method: "POST",
    headers: { ...bearer(await reviewer()), "content-type": "application/json" },
    body,
    duplex: "half",
  } as RequestInit);

  assert.equal(response.status, 413);
  assert.equal(seen.length, 0);
});
