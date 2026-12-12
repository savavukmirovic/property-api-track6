import assert from "node:assert/strict";
import { test } from "node:test";

import {
  type AccountConfig,
  DEFAULT_AUTH_SECRET,
  accounts,
  hashPassword,
  isStrongSecret,
  parseHash,
  verifyPassword,
} from "../src/accounts.js";

const PASSWORD = "correct horse battery staple";
const HASH = hashPassword(PASSWORD);
const STRONG = "s".repeat(64);

function config(changes: Partial<AccountConfig> = {}): AccountConfig {
  return {
    authSecret: STRONG,
    demoEmail: "demo@example.com",
    demoPassword: "demo",
    reviewerEmail: "Reviewer@Example.com",
    reviewerName: "A Reviewer",
    reviewerPasswordHash: HASH,
    ...changes,
  };
}

test("a password hash verifies its password and nothing else", async () => {
  assert.equal(await verifyPassword(PASSWORD, HASH), true);
  assert.equal(await verifyPassword(`${PASSWORD} `, HASH), false);
  assert.equal(await verifyPassword("", HASH), false);
});

test("a password is checked off the event loop", async () => {
  let ran = false;
  const checking = verifyPassword(PASSWORD, HASH);
  setImmediate(() => {
    ran = true;
  });
  assert.equal(await checking, true);
  assert.ok(ran, "the event loop ran while the hash was checked");
});

test("a hash has no dollar sign, so compose never interpolates it", () => {
  assert.equal(HASH.includes("$"), false);
  assert.match(HASH, /^scrypt:32768:8:1:[\w-]{22}:[\w-]{43}$/);
});

test("the same password hashes differently each time", () => {
  assert.notEqual(hashPassword(PASSWORD), hashPassword(PASSWORD));
});

test("a malformed or too costly hash is refused, never thrown on", async () => {
  for (const stored of [
    "",
    "plain",
    HASH.replace("scrypt", "bcrypt"),
    HASH.replace(":32768:", ":0:"),
    HASH.replace(":32768:", ":4194304:"),
    HASH.slice(0, -4),
  ]) {
    assert.equal(parseHash(stored), undefined, stored);
    assert.equal(await verifyPassword(PASSWORD, stored), false, stored);
  }
});

test("a secret is strong at 32 characters, and the dev default never is", () => {
  assert.ok(isStrongSecret("x".repeat(32)));
  assert.equal(isStrongSecret("x".repeat(31)), false);
  assert.equal(isStrongSecret(DEFAULT_AUTH_SECRET), false);
});

test("the reviewer exists with a strong secret, a name and a valid hash", async () => {
  const found = accounts(config());
  const reviewer = found.get("reviewer@example.com");
  assert.ok(reviewer);
  assert.equal(reviewer.role, "reviewer");
  assert.equal(reviewer.displayName, "A Reviewer");
  assert.equal(await reviewer.passwordMatches(PASSWORD), true);
  assert.equal(await reviewer.passwordMatches("wrong"), false);
  assert.equal(found.get("demo@example.com")?.role, "viewer");
});

for (const [why, changes] of [
  ["a weak secret", { authSecret: "short" }],
  ["the default secret", { authSecret: DEFAULT_AUTH_SECRET }],
  ["no hash", { reviewerPasswordHash: "" }],
  ["a broken hash", { reviewerPasswordHash: "scrypt:1" }],
  ["no name", { reviewerName: "  " }],
  ["no email", { reviewerEmail: "" }],
  ["the demo user's email", { reviewerEmail: "demo@example.com" }],
] as const) {
  test(`there is no reviewer with ${why}`, () => {
    const found = accounts(config(changes));
    assert.equal([...found.values()].some((account) => account.role === "reviewer"), false);
    assert.equal(found.get("demo@example.com")?.role, "viewer");
  });
}
