import { NextResponse, type NextRequest } from "next/server";
import {
  ACCESS_COOKIE, API_DOWN, API_PREFIX, REFRESH_COOKIE, callerHeaders, clearSession, errorBody, refreshTokens, sameOrigin,
  setSession, type TokenPair,
} from "@/lib/server/session";

/** Token endpoints answer with tokens, so the browser may not reach them through this proxy. */
const BLOCKED = new Set(["auth/login", "auth/refresh", "auth/logout"]);
const PASS_BACK = ["content-type", "content-disposition", "x-request-id", "retry-after"];

async function forward(req: NextRequest, ctx: { params: Promise<{ path: string[] }> }) {
  const { path } = await ctx.params;
  const target = path.join("/");
  if (BLOCKED.has(target) || path.some((p) => p === ".." || p === "."))
    return NextResponse.json(errorBody("not_found", "not found"), { status: 404 });
  const write = req.method !== "GET";
  if (write && !sameOrigin(req))
    return NextResponse.json(errorBody("forbidden", "cross-site request refused"), { status: 403 });

  const url = `${API_PREFIX}/${path.map(encodeURIComponent).join("/")}${req.nextUrl.search}`;
  const headers = callerHeaders(req);
  const body = write ? await req.text() : undefined;
  let access = req.cookies.get(ACCESS_COOKIE)?.value;
  const refresh = req.cookies.get(REFRESH_COOKIE)?.value;
  let fresh: TokenPair | null = null;

  const renew = async (): Promise<number | null> => {
    if (!refresh) return 401;
    const r = await refreshTokens(refresh, headers);
    if (!r.ok) return r.status;
    fresh = r.tokens;
    access = r.tokens.access_token;
    return null;
  };
  const call = () =>
    fetch(url, {
      method: req.method,
      headers: { ...headers, authorization: `Bearer ${access}`, ...(write ? { "content-type": "application/json" } : {}) },
      body: body || undefined,
      cache: "no-store",
    });
  const ended = (status: number) => {
    if (status !== 401)
      return NextResponse.json(errorBody("api_unreachable", API_DOWN), { status: status === 429 ? 429 : 502 });
    const res = NextResponse.json(errorBody("unauthorized", "your session has ended; log in again"), { status: 401 });
    clearSession(res);
    return res;
  };

  let r: Response;
  try {
    if (!access) {
      const failed = await renew();
      if (failed) return ended(failed);
    }
    r = await call();
    if (r.status === 401 && !fresh) {
      const failed = await renew();
      if (failed) return ended(failed);
      r = await call();
    }
  } catch {
    return NextResponse.json(errorBody("api_unreachable", API_DOWN), { status: 502 });
  }
  if (r.status === 401) return ended(401);
  const out = new Headers({ "cache-control": "no-store" });
  for (const k of PASS_BACK) {
    const v = r.headers.get(k);
    if (v) out.set(k, v);
  }
  const res = new NextResponse(r.body, { status: r.status, headers: out });
  if (fresh) setSession(res, fresh);
  return res;
}

export { forward as GET, forward as POST, forward as PUT, forward as PATCH, forward as DELETE };
