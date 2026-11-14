import { createHmac, randomBytes, timingSafeEqual } from "node:crypto";

import { config } from "./config.js";
import type { AuthUser } from "./contract.js";
import { BffError } from "./errors.js";

type TokenPayload = {
  sub: string;
  email: string;
  typ: "access" | "refresh";
  exp: number;
};

const revokedRefreshTokens = new Set<string>();

const USERS = new Map<string, AuthUser>([
  [
    config.demoEmail.toLowerCase(),
    { id: "demo-user", email: config.demoEmail.toLowerCase() },
  ],
]);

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

export function authenticate(email: string, password: string): AuthUser {
  const user = USERS.get(email.trim().toLowerCase());
  if (!user || password !== config.demoPassword) {
    throw new BffError(401, { error: "unauthorized", message: "Invalid email or password", kind: "unauthorized" });
  }
  return user;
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
  const payload = decodeToken(token, "access");
  return { id: payload.sub, email: payload.email };
}

export function verifyRefresh(token: string | undefined): AuthUser {
  if (!token) {
    throw new BffError(401, { error: "unauthorized", message: "Missing refresh token", kind: "unauthorized" });
  }
  if (revokedRefreshTokens.has(token)) {
    throw new BffError(401, { error: "unauthorized", message: "Session ended", kind: "unauthorized" });
  }
  const payload = decodeToken(token, "refresh");
  return { id: payload.sub, email: payload.email };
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