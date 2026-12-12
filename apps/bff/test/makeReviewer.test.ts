import assert from "node:assert/strict";
import { lstatSync, mkdtempSync, readFileSync, rmSync, statSync, symlinkSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { after, test } from "node:test";

import { verifyPassword } from "../src/accounts.js";
import { envValue, makeReviewer, withValues } from "../scripts/make-reviewer.js";

/** make reviewer, on temporary files: never the repository's .env. */

const folder = mkdtempSync(join(tmpdir(), "make-reviewer-"));
const SECRET = "a".repeat(64);
const PASSWORD = "the-password-shown-once";
let count = 0;

after(() => {
  rmSync(folder, { recursive: true, force: true });
});

function envFile(text: string): string {
  count += 1;
  const path = join(folder, `env-${count}`);
  writeFileSync(path, text, { mode: 0o644 });
  return path;
}

test("it writes the account, keeps every other line, and shows the password once", async () => {
  const before = `POSTGRES_PASSWORD=kept\nAUTH_SECRET=${SECRET}\nREVIEWER_NAME=Old Name\nLOG_LEVEL=INFO\n`;
  const path = envFile(before);

  const outcome = makeReviewer(path, " Reviewer@Example.com ", "Ana Reviewer", PASSWORD);

  assert.equal(outcome.code, 0);
  const after = readFileSync(path, "utf8");
  assert.equal(envValue(after, "POSTGRES_PASSWORD"), "kept");
  assert.equal(envValue(after, "AUTH_SECRET"), SECRET);
  assert.equal(envValue(after, "LOG_LEVEL"), "INFO");
  assert.equal(envValue(after, "REVIEWER_EMAIL"), "reviewer@example.com");
  assert.equal(envValue(after, "REVIEWER_NAME"), "Ana Reviewer");
  assert.equal(after.split("\n")[2], "REVIEWER_NAME=Ana Reviewer");
  assert.equal(await verifyPassword(PASSWORD, envValue(after, "REVIEWER_PASSWORD_HASH") ?? ""), true);
  assert.equal(after.includes(PASSWORD), false);
  assert.equal(statSync(path).mode & 0o777, 0o600);
  const said = outcome.said.join("\n");
  assert.equal(said.split(PASSWORD).length, 2);
  assert.equal(said.includes(SECRET), false);
  assert.equal(said.includes("kept"), false);
});

test("a second run replaces the account, in place", async () => {
  const path = envFile(`AUTH_SECRET=${SECRET}\n`);
  makeReviewer(path, "one@example.com", "First Reviewer", "first-password");

  makeReviewer(path, "two@example.com", "Second Reviewer", "second-password");

  const after = readFileSync(path, "utf8");
  assert.equal(after.match(/^REVIEWER_EMAIL=/gm)?.length, 1);
  assert.equal(envValue(after, "REVIEWER_EMAIL"), "two@example.com");
  assert.equal(await verifyPassword("second-password", envValue(after, "REVIEWER_PASSWORD_HASH") ?? ""), true);
});

test("a linked .env is written through its link", () => {
  const target = envFile(`AUTH_SECRET=${SECRET}\n`);
  const link = join(folder, "linked.env");
  symlinkSync(target, link);

  assert.equal(makeReviewer(link, "r@example.com", "A Reviewer", PASSWORD).code, 0);

  assert.ok(lstatSync(link).isSymbolicLink());
  assert.equal(envValue(readFileSync(target, "utf8"), "REVIEWER_EMAIL"), "r@example.com");
});

for (const [why, text] of [
  ["no AUTH_SECRET", "POSTGRES_PASSWORD=kept\n"],
  ["a short AUTH_SECRET", "AUTH_SECRET=short\n"],
  ["the dev default", "AUTH_SECRET=dev-only-change-in-production\n"],
] as const) {
  test(`with ${why} it refuses and changes nothing`, () => {
    const path = envFile(text);

    const outcome = makeReviewer(path, "r@example.com", "A Reviewer", PASSWORD);

    assert.equal(outcome.code, 1);
    assert.equal(readFileSync(path, "utf8"), text);
    assert.equal(outcome.said.join("\n").includes(PASSWORD), false);
  });
}

for (const [email, name] of [
  ["not-an-address", "A Reviewer"],
  ["r@example.com", "X"],
  ["r@example.com", "Name $HOME"],
  ["r@example.com", "Name # comment"],
  ["r@example.com", "O'Brien"],
  ["r@example.com", "Line\nBreak"],
] as const) {
  test(`it refuses ${JSON.stringify([email, name])}`, () => {
    const path = envFile(`AUTH_SECRET=${SECRET}\n`);

    assert.equal(makeReviewer(path, email, name, PASSWORD).code, 2);
    assert.equal(readFileSync(path, "utf8"), `AUTH_SECRET=${SECRET}\n`);
  });
}

test("with no .env it says to run make env", () => {
  const outcome = makeReviewer(join(folder, "missing.env"), "r@example.com", "A Reviewer", PASSWORD);

  assert.equal(outcome.code, 1);
  assert.match(outcome.said.join("\n"), /make env/);
});

test("withValues appends what is missing and keeps a file without a final newline whole", () => {
  assert.equal(withValues("A=1", { B: "2" }), "A=1\nB=2\n");
  assert.equal(withValues("A=1\nB=old\n", { B: "2" }), "A=1\nB=2\n");
});
