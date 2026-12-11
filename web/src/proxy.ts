import { type NextRequest, NextResponse } from "next/server";

/**
 * Send a request without a session cookie straight to /login, with `next` so sign-in returns to the
 * page. In live mode this is only an optimistic check: the API still verifies every request, and an
 * expired session is caught by `live()` in lib/api/client.ts. In the sample-data demo the cookie is
 * the demo account's, so the demo walks through sign-in like the product.
 */
export function proxy(request: NextRequest) {
  if (request.cookies.has("cs_session")) return NextResponse.next();
  const login = new URL("/login", request.url);
  login.searchParams.set("next", request.nextUrl.pathname + request.nextUrl.search);
  return NextResponse.redirect(login);
}

export const config = {
  // Pages only: not the login page itself, Next.js assets or files with an extension.
  matcher: ["/((?!login|_next/|.*\\..*).*)"],
};
