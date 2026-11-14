import type { IncomingMessage, ServerResponse } from "node:http";

import type { ErrorBody } from "./errors.js";
import { BffError } from "./errors.js";

export function writeJson(res: ServerResponse, status: number, body: unknown): void {
  const payload = JSON.stringify(body);
  res.writeHead(status, { "content-type": "application/json; charset=utf-8" });
  res.end(payload);
}

export function writeError(res: ServerResponse, status: number, body: ErrorBody): void {
  writeJson(res, status, body);
}

export async function readJsonBody<T>(req: IncomingMessage): Promise<T | undefined> {
  const chunks: Buffer[] = [];
  for await (const chunk of req) {
    chunks.push(typeof chunk === "string" ? Buffer.from(chunk) : chunk);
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