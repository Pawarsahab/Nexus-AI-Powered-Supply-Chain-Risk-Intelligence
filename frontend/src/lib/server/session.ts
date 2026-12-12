/**
 * The browser never sees an API token. They live in httpOnly cookies on this site, and the
 * Next.js server adds the access token to each call it forwards to FastAPI.
 */
import type { NextRequest, NextResponse } from "next/server";

export const API_URL = (process.env.NEXUS_API_URL ?? "http://127.0.0.1:8001").replace(/\/$/, "");
export const API_PREFIX = `${API_URL}/api/v1`;
export const ACCESS_COOKIE = "nexus_at";
export const REFRESH_COOKIE = "nexus_rt";
const REFRESH_DAYS = 7;

export interface TokenPair {
  access_token: string;
  refresh_token: string;
  expires_in: number;
  user: unknown;
}

const base = {
  httpOnly: true,
  sameSite: "strict" as const,
  path: "/",
  secure: process.env.NEXUS_COOKIE_SECURE === "1",
};

export function setSession(res: NextResponse, t: TokenPair): void {
  // The access cookie ends 30 s before the token does, so a call never carries one about to expire.
  res.cookies.set(ACCESS_COOKIE, t.access_token, { ...base, maxAge: Math.max(30, t.expires_in - 30) });
  res.cookies.set(REFRESH_COOKIE, t.refresh_token, { ...base, maxAge: REFRESH_DAYS * 86400 });
}

export function clearSession(res: NextResponse): void {
  res.cookies.set(ACCESS_COOKIE, "", { ...base, maxAge: 0 });
  res.cookies.set(REFRESH_COOKIE, "", { ...base, maxAge: 0 });
}

/** Headers about the caller, so the API's audit log and login limits see the browser and not this server. */
export function callerHeaders(req: NextRequest): Record<string, string> {
  const h: Record<string, string> = {};
  for (const k of ["user-agent", "x-request-id"]) {
    const v = req.headers.get(k);
    if (v) h[k] = v;
  }
  // Anyone can send this header, so it counts only behind our own proxy, which puts the real address last.
  if (process.env.NEXUS_TRUST_PROXY === "1") {
    const ip = req.headers.get("x-forwarded-for")?.split(",").at(-1)?.trim();
    if (ip) h["x-forwarded-for"] = ip;
  }
  return h;
}

/** A write must come from this site's own pages (on top of SameSite=Strict cookies). */
export function sameOrigin(req: NextRequest): boolean {
  const site = req.headers.get("sec-fetch-site");
  if (site && site !== "same-origin") return false;
  const origin = req.headers.get("origin");
  if (!origin) return site === "same-origin";
  try {
    return new URL(origin).host === req.headers.get("host");
  } catch {
    return false;
  }
}

type RefreshResult = { ok: true; tokens: TokenPair } | { ok: false; status: number };

/**
 * A refresh token works once, and using it twice revokes the whole login. A page sends many calls
 * at once, so calls holding the same token share one refresh and its result for a minute.
 */
const inFlight: Map<string, Promise<RefreshResult>> = ((
  globalThis as unknown as { __nexusRefresh?: Map<string, Promise<RefreshResult>> }
).__nexusRefresh ??= new Map());

export function refreshTokens(token: string, headers: Record<string, string>): Promise<RefreshResult> {
  const known = inFlight.get(token);
  if (known) return known;
  const p = (async (): Promise<RefreshResult> => {
    try {
      const r = await fetch(`${API_PREFIX}/auth/refresh`, {
        method: "POST",
        headers: { ...headers, "content-type": "application/json" },
        body: JSON.stringify({ refresh_token: token }),
        cache: "no-store",
      });
      if (!r.ok) return { ok: false, status: r.status };
      return { ok: true, tokens: (await r.json()) as TokenPair };
    } catch {
      return { ok: false, status: 502 };
    }
  })();
  inFlight.set(token, p);
  void p.then((r) => {
    // A failure that may pass (API down, rate limit) must not be remembered.
    const keep = r.ok || r.status === 401 ? 60_000 : 0;
    setTimeout(() => inFlight.delete(token), keep).unref?.();
  });
  return p;
}

export function errorBody(code: string, message: string) {
  return { error: { code, message, details: [] }, request_id: null };
}

export const API_DOWN = "The NEXUS API did not answer. Check that it is running, then try again.";
