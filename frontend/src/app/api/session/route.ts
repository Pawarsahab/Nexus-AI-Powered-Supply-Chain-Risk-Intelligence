import { NextResponse, type NextRequest } from "next/server";
import {
  ACCESS_COOKIE, API_DOWN, API_PREFIX, REFRESH_COOKIE, callerHeaders, clearSession, errorBody, refreshTokens, sameOrigin, setSession,
  type TokenPair,
} from "@/lib/server/session";

/** Log in: exchanges email and password for tokens, which stay in httpOnly cookies. */
export async function POST(req: NextRequest) {
  if (!sameOrigin(req)) return NextResponse.json(errorBody("forbidden", "cross-site request refused"), { status: 403 });
  let email = "";
  let password = "";
  try {
    const b = (await req.json()) as { email?: unknown; password?: unknown };
    email = String(b.email ?? "");
    password = String(b.password ?? "");
  } catch {
    return NextResponse.json(errorBody("validation_error", "send email and password as JSON"), { status: 422 });
  }
  let r: Response;
  try {
    r = await fetch(`${API_PREFIX}/auth/login`, {
      method: "POST",
      headers: { ...callerHeaders(req), "content-type": "application/x-www-form-urlencoded" },
      body: new URLSearchParams({ username: email, password }),
      cache: "no-store",
    });
  } catch {
    return NextResponse.json(errorBody("api_unreachable", API_DOWN), { status: 502 });
  }
  const body: unknown = await r.json().catch(() => errorBody("api_error", "unexpected answer from the API"));
  if (!r.ok) return NextResponse.json(body, { status: r.status });
  const t = body as TokenPair;
  const res = NextResponse.json({ user: t.user });
  setSession(res, t);
  return res;
}

/** Log out: revokes the refresh token at the API and clears the cookies even if the API is down. */
export async function DELETE(req: NextRequest) {
  if (!sameOrigin(req)) return NextResponse.json(errorBody("forbidden", "cross-site request refused"), { status: 403 });
  let at = req.cookies.get(ACCESS_COOKIE)?.value;
  let rt = req.cookies.get(REFRESH_COOKIE)?.value;
  if (!at && rt) {
    // The short access token has run out. Get one more, so the login is really revoked and not only forgotten here.
    const r = await refreshTokens(rt, callerHeaders(req));
    if (r.ok) ({ access_token: at, refresh_token: rt } = r.tokens);
  }
  let revoked = false;
  if (at && rt) {
    try {
      const r = await fetch(`${API_PREFIX}/auth/logout`, {
        method: "POST",
        headers: { ...callerHeaders(req), authorization: `Bearer ${at}`, "content-type": "application/json" },
        body: JSON.stringify({ refresh_token: rt }),
        cache: "no-store",
      });
      revoked = r.ok;
    } catch {
      /* the cookies are cleared either way */
    }
  }
  const res = NextResponse.json({ status: "logged_out", revoked });
  clearSession(res);
  return res;
}
