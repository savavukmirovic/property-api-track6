import { createHmac, randomBytes, timingSafeEqual } from "node:crypto";

import { type Account, accounts, hashPassword, publicUser, verifyPassword } from "./accounts.js";
import { config } from "./config.js";
import type { AuthUser, Role } from "./contract.js";
import { BffError } from "./errors.js";

type TokenPayload = {
  sub: string;
  email: string;
  typ: "access" | "refresh";
  exp: number;
};

const revokedRefreshTokens = new Set<string>();

const USERS = accounts(config);
const USERS_BY_ID = new Map<string, Account>([...USERS.values()].map((account) => [account.id, account]));
// Checked when the email is unknown, so that a wrong email costs as long as a wrong password.
const DUMMY_HASH = hashPassword(randomBytes(16).toString("hex"));

function unauthorized(message: string): BffError {
  return new BffError(401, { error: "unauthorized", message, kind: "unauthorized" });
}

/** The account a verified token names, with its role from here; 401 if it no longer exists. */
function accountFor(payload: TokenPayload): AuthUser {
  const account = USERS_BY_ID.get(payload.sub);
  if (!account || account.email !== payload.email) {
    throw unauthorized("Session no longer valid");
  }
  return publicUser(account);
}

function sign(data: string): string {
  return createHmac("sha256", config.authSecret).update(data).digest("base64url");
}

function encodeToken(payload: TokenPayload): string {
  const body = Buffer.from(JSON.stringify(payload)).toString("base64url");
  const sig = sign(body);
  return `${body}.${sig}`;
}

function decodeToken(token: string, expectedTyp: TokenPayload["typ"]): TokenPayload {
  const [body, sig] = token.split(".");
  if (!body || !sig) {
    throw new BffError(401, { error: "unauthorized", message: "Invalid token", kind: "unauthorized" });
  }
  const expected = sign(body);
  const a = Buffer.from(sig);
  const b = Buffer.from(expected);
  if (a.length !== b.length || !timingSafeEqual(a, b)) {
    throw new BffError(401, { error: "unauthorized", message: "Invalid token", kind: "unauthorized" });
  }
  const payload = JSON.parse(Buffer.from(body, "base64url").toString("utf8")) as TokenPayload;
  if (payload.typ !== expectedTyp || payload.exp <= Math.floor(Date.now() / 1000)) {
    throw new BffError(401, { error: "unauthorized", message: "Token expired", kind: "unauthorized" });
  }
  return payload;
}

export async function authenticate(email: string, password: string): Promise<AuthUser> {
  const account = USERS.get(email.trim().toLowerCase());
  if (!account) {
    await verifyPassword(password, DUMMY_HASH);
    throw unauthorized("Invalid email or password");
  }
  if (!(await account.passwordMatches(password))) {
    throw unauthorized("Invalid email or password");
  }
  return publicUser(account);
}

export function issueTokens(user: AuthUser): { accessToken: string; refreshToken: string; expiresIn: number } {
  const now = Math.floor(Date.now() / 1000);
  const accessToken = encodeToken({
    sub: user.id,
    email: user.email,
    typ: "access",
    exp: now + config.accessTtlSeconds,
  });
  const refreshToken = encodeToken({
    sub: user.id,
    email: user.email,
    typ: "refresh",
    exp: now + config.refreshTtlSeconds,
  });
  return { accessToken, refreshToken, expiresIn: config.accessTtlSeconds };
}

export function verifyAccess(authHeader: string | undefined): AuthUser {
  if (!authHeader?.startsWith("Bearer ")) {
    throw new BffError(401, { error: "unauthorized", message: "Missing access token", kind: "unauthorized" });
  }
  const token = authHeader.slice("Bearer ".length);
  return accountFor(decodeToken(token, "access"));
}

/** The signed-in user, if their role is ``role``: 401 when not signed in, 403 otherwise. */
export function requireRole(authHeader: string | undefined, role: Role): AuthUser {
  const user = verifyAccess(authHeader);
  if (user.role !== role) {
    throw new BffError(403, {
      error: "forbidden",
      message: `This needs the ${role} role`,
      kind: "forbidden",
    });
  }
  return user;
}

export function verifyRefresh(token: string | undefined): AuthUser {
  if (!token) {
    throw new BffError(401, { error: "unauthorized", message: "Missing refresh token", kind: "unauthorized" });
  }
  if (revokedRefreshTokens.has(token)) {
    throw new BffError(401, { error: "unauthorized", message: "Session ended", kind: "unauthorized" });
  }
  return accountFor(decodeToken(token, "refresh"));
}

export function revokeRefreshToken(token: string): void {
  revokedRefreshTokens.add(token);
}

export function optionalUser(authHeader: string | undefined): AuthUser | undefined {
  try {
    return verifyAccess(authHeader);
  } catch {
    return undefined;
  }
}

export function newGuestId(): string {
  return `guest-${randomBytes(8).toString("hex")}`;
}