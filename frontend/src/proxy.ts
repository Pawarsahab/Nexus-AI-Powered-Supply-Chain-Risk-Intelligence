import { NextResponse, type NextRequest } from "next/server";

/**
 * Pages load nothing from other hosts, and only scripts carrying this page view's random nonce run, so
 * text that slipped into a page as a script would do nothing. Next.js reads the nonce from the request's policy.
 */
export function contentSecurityPolicy(nonce: string): string {
  const dev = process.env.NODE_ENV === "development";
  return [
    "default-src 'self'",
    `script-src 'self' 'nonce-${nonce}' 'strict-dynamic'${dev ? " 'unsafe-eval'" : ""}`,
    "style-src 'self' 'unsafe-inline'", // charts and the network map set style attributes
    "img-src 'self' data: blob:",
    "font-src 'self'",
    `connect-src 'self'${dev ? " ws://localhost:* ws://127.0.0.1:*" : ""}`,
    "object-src 'none'",
    "frame-ancestors 'none'",
    "form-action 'self'",
    "base-uri 'self'",
  ].join("; ");
}

/**
 * Also sends visitors without a session to the login page. That is only a convenience: every API call is
 * checked by FastAPI, so a forged cookie shows an empty page and nothing else.
 */
export function proxy(req: NextRequest) {
  const signedIn = req.cookies.has("nexus_rt");
  const { pathname, search } = req.nextUrl;
  if (pathname === "/login" && signedIn) return NextResponse.redirect(new URL("/", req.url));
  if (pathname !== "/login" && !signedIn) {
    const to = new URL("/login", req.url);
    if (pathname !== "/") to.searchParams.set("next", pathname + search);
    return NextResponse.redirect(to);
  }
  const nonce = btoa(crypto.randomUUID());
  const csp = contentSecurityPolicy(nonce);
  const headers = new Headers(req.headers);
  headers.set("x-nonce", nonce);
  headers.set("content-security-policy", csp);
  const res = NextResponse.next({ request: { headers } });
  res.headers.set("content-security-policy", csp);
  return res;
}

export const config = { matcher: ["/((?!api/|_next/|favicon.ico|.*\\.(?:svg|png|json)$).*)"] };
