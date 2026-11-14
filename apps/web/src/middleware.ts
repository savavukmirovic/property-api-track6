import type { NextRequest } from "next/server";
import { NextResponse } from "next/server";

export function middleware(request: NextRequest): NextResponse {
  if (!request.nextUrl.pathname.startsWith("/watchlist")) {
    return NextResponse.next();
  }
  const refresh = request.cookies.get("refresh_token");
  if (!refresh) {
    const login = new URL("/login", request.url);
    login.searchParams.set("returnTo", request.nextUrl.pathname);
    return NextResponse.redirect(login);
  }
  return NextResponse.next();
}

export const config = {
  matcher: ["/watchlist"],
};