import { randomBytes, scrypt, scryptSync, timingSafeEqual } from "node:crypto";

import type { AuthUser } from "./contract.js";

/**
 * The BFF's accounts: the demo viewer, and a reviewer when one is configured.
 *
 * The reviewer exists only with a strong AUTH_SECRET (32 characters or more, not the
 * dev default) and a password hash from `make reviewer`: with a weak secret, anyone who
 * knows the default could sign a token. A role is never read from a token: it is looked
 * up here, by the token's subject, on every request.
 */

export const DEFAULT_AUTH_SECRET = "dev-only-change-in-production";
export const MIN_AUTH_SECRET_LENGTH = 32;
export const REVIEWER_ID = "reviewer";

// scrypt: N 2^15, r 8, p 1 (about 32 MiB and a tenth of a second per check).
const SCRYPT = { N: 32_768, r: 8, p: 1, maxmem: 64 * 1024 * 1024 } as const;
const KEY_LENGTH = 32;

export type AccountConfig = {
  authSecret: string;
  demoEmail: string;
  demoPassword: string;
  reviewerEmail: string;
  reviewerName: string;
  reviewerPasswordHash: string;
};

export type Account = AuthUser & { passwordMatches(password: string): Promise<boolean> };

export function isStrongSecret(secret: string): boolean {
  return secret.length >= MIN_AUTH_SECRET_LENGTH && secret !== DEFAULT_AUTH_SECRET;
}

/** `scrypt:N:r:p:salt:hash`, salt and hash base64url: no `$`, which compose would read. */
export function hashPassword(password: string, salt: Buffer = randomBytes(16)): string {
  const key = scryptSync(password, salt, KEY_LENGTH, SCRYPT);
  return ["scrypt", SCRYPT.N, SCRYPT.r, SCRYPT.p, salt.toString("base64url"), key.toString("base64url")].join(":");
}

type ParsedHash = { N: number; r: number; p: number; salt: Buffer; key: Buffer };

export function parseHash(stored: string): ParsedHash | undefined {
  const parts = stored.split(":");
  if (parts.length !== 6 || parts[0] !== "scrypt") {
    return undefined;
  }
  const [N, r, p] = parts.slice(1, 4).map(Number);
  const salt = Buffer.from(parts[4] ?? "", "base64url");
  const key = Buffer.from(parts[5] ?? "", "base64url");
  if (!N || !r || !p || N > 1_048_576 || r > 16 || p > 4 || salt.length < 16 || key.length !== KEY_LENGTH) {
    return undefined;
  }
  return { N, r, p, salt, key };
}

/**
 * Whether `password` is the one `stored` was made from. The scrypt runs on libuv's thread
 * pool, not on the event loop: a check costs about a tenth of a second, and a burst of
 * logins must not stall every other request.
 */
export async function verifyPassword(password: string, stored: string): Promise<boolean> {
  const parsed = parseHash(stored);
  if (!parsed) {
    return false;
  }
  const options = { N: parsed.N, r: parsed.r, p: parsed.p, maxmem: SCRYPT.maxmem * 4 };
  const key = await new Promise<Buffer>((resolve, reject) => {
    scrypt(password, parsed.salt, KEY_LENGTH, options, (error, derived) => {
      if (error) {
        reject(error);
      } else {
        resolve(derived);
      }
    });
  });
  return timingSafeEqual(key, parsed.key);
}

function sameText(given: string, expected: string): boolean {
  const a = Buffer.from(given);
  const b = Buffer.from(expected);
  return a.length === b.length && timingSafeEqual(a, b);
}

/** Every account this configuration allows, by lower-cased email. */
export function accounts(config: AccountConfig): Map<string, Account> {
  const found = new Map<string, Account>();
  const demoEmail = config.demoEmail.trim().toLowerCase();
  found.set(demoEmail, {
    id: "demo-user",
    email: demoEmail,
    role: "viewer",
    displayName: "Demo user",
    passwordMatches: async (password) => sameText(password, config.demoPassword),
  });
  const reviewerEmail = config.reviewerEmail.trim().toLowerCase();
  const reviewerName = config.reviewerName.trim();
  if (
    reviewerEmail &&
    reviewerName &&
    reviewerEmail !== demoEmail &&
    parseHash(config.reviewerPasswordHash) &&
    isStrongSecret(config.authSecret)
  ) {
    found.set(reviewerEmail, {
      id: REVIEWER_ID,
      email: reviewerEmail,
      role: "reviewer",
      displayName: reviewerName,
      passwordMatches: (password) => verifyPassword(password, config.reviewerPasswordHash),
    });
  }
  return found;
}

/** The public part of an account, as a token's subject resolves to it. */
export function publicUser(account: Account): AuthUser {
  return { id: account.id, email: account.email, role: account.role, displayName: account.displayName };
}
