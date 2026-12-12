import { randomBytes } from "node:crypto";
import { chmodSync, existsSync, readFileSync, writeFileSync } from "node:fs";
import { parseArgs } from "node:util";

import { hashPassword, isStrongSecret } from "../src/accounts.js";

/**
 * `make reviewer EMAIL=... NAME="..."`: create the reviewer account, or replace it.
 *
 * It writes REVIEWER_EMAIL, REVIEWER_NAME and REVIEWER_PASSWORD_HASH into .env, where the
 * BFF reads them (compose passes them in). The password is new and random. It is printed
 * once, here, and never stored: .env keeps only its scrypt hash. Run it in your own
 * terminal. No other value of .env is printed or changed, and the file stays readable by
 * its owner only. The reviewer needs a strong AUTH_SECRET, which `make env` writes.
 */

export const KEYS = ["REVIEWER_EMAIL", "REVIEWER_NAME", "REVIEWER_PASSWORD_HASH"] as const;
const EMAIL = /^[^\s@'"$#\\]+@[^\s@'"$#\\]+\.[^\s@'"$#\\]+$/;
// Letters, digits, spaces and . , - only: compose reads the value unquoted.
const NAME = /^[\p{L}\p{N}][\p{L}\p{N} .,-]{0,98}[\p{L}\p{N}.]$/u;

export function newPassword(): string {
  return randomBytes(18).toString("base64url");
}

/** The value of ``key`` in an .env text, as compose reads a plain KEY=value line. */
export function envValue(text: string, key: string): string | undefined {
  for (const line of text.split("\n")) {
    if (line.startsWith(`${key}=`)) {
      return line.slice(key.length + 1).trim().replace(/^(['"])(.*)\1$/, "$2");
    }
  }
  return undefined;
}

/** ``text`` with each key set: its line replaced where it is, appended where it is not. */
export function withValues(text: string, values: Record<string, string>): string {
  const lines = text.split("\n");
  const left = new Map(Object.entries(values));
  const updated = lines.map((line) => {
    for (const [key, value] of left) {
      if (line.startsWith(`${key}=`)) {
        left.delete(key);
        return `${key}=${value}`;
      }
    }
    return line;
  });
  if (updated.length > 0 && updated[updated.length - 1] === "") {
    updated.pop();
  }
  for (const [key, value] of left) {
    updated.push(`${key}=${value}`);
  }
  return `${updated.join("\n")}\n`;
}

export type Outcome = { code: number; said: string[] };

export function makeReviewer(envFile: string, email: string, name: string, password = newPassword()): Outcome {
  const cleanEmail = email.trim().toLowerCase();
  const cleanName = name.trim();
  if (!EMAIL.test(cleanEmail)) {
    return { code: 2, said: ["make reviewer: EMAIL must be an address, e.g. EMAIL=reviewer@example.com"] };
  }
  if (!NAME.test(cleanName)) {
    return {
      code: 2,
      said: ["make reviewer: NAME must be 2 to 100 letters, digits, spaces and . , - (it signs reviews)"],
    };
  }
  if (!existsSync(envFile)) {
    return { code: 1, said: ["make reviewer: no .env: run `make env` first"] };
  }
  const text = readFileSync(envFile, "utf8");
  if (!isStrongSecret(envValue(text, "AUTH_SECRET") ?? "")) {
    return {
      code: 1,
      said: ["make reviewer: .env has no strong AUTH_SECRET, and a reviewer needs one: run `make env` first"],
    };
  }
  writeFileSync(
    envFile,
    withValues(text, {
      REVIEWER_EMAIL: cleanEmail,
      REVIEWER_NAME: cleanName,
      REVIEWER_PASSWORD_HASH: hashPassword(password),
    }),
  );
  chmodSync(envFile, 0o600);
  return {
    code: 0,
    said: [
      `make reviewer: ${KEYS.join(", ")} written to .env`,
      `make reviewer: sign in as ${cleanEmail} with this password. It is shown once and stored nowhere:`,
      "",
      `    ${password}`,
      "",
      "make reviewer: then restart the BFF: docker compose up -d bff",
    ],
  };
}

function main(): number {
  const { values } = parseArgs({
    options: {
      "env-file": { type: "string" },
      email: { type: "string", default: "" },
      name: { type: "string", default: "" },
    },
  });
  const envFile = values["env-file"];
  if (!envFile) {
    process.stderr.write("usage: make-reviewer.ts --env-file PATH --email ADDRESS --name NAME\n");
    return 2;
  }
  const outcome = makeReviewer(envFile, values.email, values.name);
  const stream = outcome.code === 0 ? process.stdout : process.stderr;
  stream.write(`${outcome.said.join("\n")}\n`);
  return outcome.code;
}

if (import.meta.url === `file://${process.argv[1]}`) {
  process.exitCode = main();
}
