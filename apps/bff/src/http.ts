import type { IncomingMessage, ServerResponse } from "node:http";

import { config } from "./config.js";
import type { ErrorBody } from "./errors.js";
import { BffError } from "./errors.js";

/** For answers that depend on who asks: never stored by a browser or a proxy. */
export const NO_STORE = { "cache-control": "no-store", vary: "Authorization" } as const;

export function writeJson(
  res: ServerResponse,
  status: number,
  body: unknown,
  headers: Record<string, string> = {},
): void {
  const payload = JSON.stringify(body);
  res.writeHead(status, { "content-type": "application/json; charset=utf-8", ...headers });
  res.end(payload);
}

export function writeError(res: ServerResponse, status: number, body: ErrorBody): void {
  writeJson(res, status, body);
}

function tooLarge(): BffError {
  return new BffError(413, {
    error: "payload_too_large",
    message: `The request body is over ${config.maxBodyBytes} bytes`,
    kind: "payload_too_large",
  });
}

/**
 * The request's JSON body; 413 past ``config.maxBodyBytes``. A declared length over the
 * limit is refused at once. Otherwise the body is read to its end, so that the answer
 * reaches the client, but nothing past the limit is kept.
 */
export async function readJsonBody<T>(req: IncomingMessage): Promise<T | undefined> {
  const declared = Number(req.headers["content-length"] ?? 0);
  if (declared > config.maxBodyBytes) {
    req.resume();
    throw tooLarge();
  }
  const chunks: Buffer[] = [];
  let size = 0;
  for await (const chunk of req) {
    const buffer = typeof chunk === "string" ? Buffer.from(chunk) : (chunk as Buffer);
    size += buffer.length;
    if (size <= config.maxBodyBytes) {
      chunks.push(buffer);
    }
  }
  if (size > config.maxBodyBytes) {
    throw tooLarge();
  }
  const raw = Buffer.concat(chunks).toString("utf8").trim();
  if (!raw) {
    return undefined;
  }
  return JSON.parse(raw) as T;
}

export function getClientIp(req: IncomingMessage): string {
  if (process.env["TRUST_PROXY"] === "1") {
    const forwarded = req.headers["x-forwarded-for"];
    if (typeof forwarded === "string" && forwarded.length > 0) {
      return forwarded.split(",")[0]?.trim() ?? "unknown";
    }
  }
  return req.socket.remoteAddress ?? "unknown";
}

export function parseUrl(req: IncomingMessage): URL {
  const host = req.headers.host ?? "localhost";
  const path = req.url ?? "/";
  return new URL(path, `http://${host}`);
}

export function handleRouteError(res: ServerResponse, err: unknown): void {
  if (err instanceof BffError) {
    writeError(res, err.status, err.body);
    return;
  }
  if (err instanceof SyntaxError) {
    writeError(res, 400, { error: "bad_request", message: "Invalid JSON body" });
    return;
  }
  writeError(res, 500, { error: "internal_error", message: "Unexpected server error" });
}

export function setCookie(
  res: ServerResponse,
  name: string,
  value: string,
  options: { maxAge?: number; httpOnly?: boolean; path?: string; sameSite?: "Lax" | "Strict" },
): void {
  const parts = [`${name}=${encodeURIComponent(value)}`, `Path=${options.path ?? "/"}`];
  if (options.httpOnly !== false) {
    parts.push("HttpOnly");
  }
  if (process.env["NODE_ENV"] === "production") {
    parts.push("Secure");
  }
  if (options.sameSite) {
    parts.push(`SameSite=${options.sameSite}`);
  }
  if (options.maxAge !== undefined) {
    parts.push(`Max-Age=${options.maxAge}`);
  }
  res.setHeader("Set-Cookie", parts.join("; "));
}

export function clearCookie(res: ServerResponse, name: string): void {
  res.setHeader("Set-Cookie", `${name}=; Path=/; HttpOnly; Max-Age=0; SameSite=Lax`);
}

export function readCookie(req: IncomingMessage, name: string): string | undefined {
  const header = req.headers.cookie;
  if (!header) {
    return undefined;
  }
  for (const part of header.split(";")) {
    const [key, ...rest] = part.trim().split("=");
    if (key === name) {
      return decodeURIComponent(rest.join("="));
    }
  }
  return undefined;
}