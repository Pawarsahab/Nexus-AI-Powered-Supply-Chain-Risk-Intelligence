import { NextResponse, type NextRequest } from "next/server";

/**
 * Sends visitors without a session to the login page. This is only a convenience: every API call is
 * checked by FastAPI, so a forged cookie shows an empty page and nothing else.
 */
export function proxy(req: NextRequest) {
  const signedIn = req.cookies.has("nexus_rt");
  const { pathname, search } = req.nextUrl;
  if (pathname === "/login") return signedIn ? NextResponse.redirect(new URL("/", req.url)) : NextResponse.next();
  if (signedIn) return NextResponse.next();
  const to = new URL("/login", req.url);
  if (pathname !== "/") to.searchParams.set("next", pathname + search);
  return NextResponse.redirect(to);
}

export const config = { matcher: ["/((?!api/|_next/|favicon.ico|.*\\.(?:svg|png|json)$).*)"] };
