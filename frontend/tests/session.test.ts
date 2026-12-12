// @vitest-environment node
import { NextRequest } from "next/server";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { GET, POST } from "@/app/api/nexus/[...path]/route";
import { DELETE as logout, POST as login } from "@/app/api/session/route";
import { proxy } from "@/proxy";

const SITE = "http://nexus.test";
const ctx = (path: string) => ({ params: Promise.resolve({ path: path.split("/") }) });
const req = (path: string, init: { method?: string; cookies?: Record<string, string>; headers?: Record<string, string>; body?: string } = {}) =>
  new NextRequest(`${SITE}${path}`, {
    method: init.method, body: init.body,
    headers: { host: "nexus.test", ...(init.cookies ? { cookie: Object.entries(init.cookies).map(([k, v]) => `${k}=${v}`).join("; ") } : {}), ...init.headers },
  });
const json = (b: unknown, status = 200) => new Response(JSON.stringify(b), { status, headers: { "content-type": "application/json" } });
const pair = (n: string) => ({ access_token: `access-${n}`, refresh_token: `refresh-${n}`, expires_in: 900, user: { email: "a@example.com" } });
const own = { origin: SITE, "sec-fetch-site": "same-origin" };

let api: ReturnType<typeof vi.fn<(url: string, init: RequestInit) => Promise<Response>>>;
beforeEach(() => { api = vi.fn(); vi.stubGlobal("fetch", api); });
afterEach(() => vi.unstubAllGlobals());

describe("login", () => {
  it("keeps tokens in httpOnly, strict cookies and out of the body", async () => {
    api.mockResolvedValue(json(pair("1")));
    const r = await login(req("/api/session", { method: "POST", headers: own, body: JSON.stringify({ email: "a@example.com", password: "p" }) }));
    expect(JSON.stringify(await r.json())).not.toMatch(/access-1|refresh-1/);
    const set = r.headers.getSetCookie();
    expect(set).toHaveLength(2);
    for (const c of set) { expect(c).toMatch(/HttpOnly/i); expect(c).toMatch(/SameSite=strict/i); }
  });
  it("passes a refusal through without cookies", async () => {
    api.mockResolvedValue(json({ error: { code: "unauthorized", message: "wrong email or password" } }, 401));
    const r = await login(req("/api/session", { method: "POST", headers: own, body: "{}" }));
    expect(r.status).toBe(401);
    expect(r.headers.getSetCookie()).toEqual([]);
  });
  it("refuses another site and says when the API is down", async () => {
    expect((await login(req("/api/session", { method: "POST", headers: { origin: "http://evil.test" }, body: "{}" }))).status).toBe(403);
    expect(api).not.toHaveBeenCalled();
    api.mockRejectedValue(new TypeError("refused"));
    expect((await login(req("/api/session", { method: "POST", headers: own, body: "{}" }))).status).toBe(502);
  });
  it("clears the cookies on logout even when the API is down", async () => {
    api.mockRejectedValue(new TypeError("refused"));
    const r = await logout(req("/api/session", { method: "DELETE", headers: own, cookies: { nexus_at: "a", nexus_rt: "r" } }));
    expect(r.headers.getSetCookie().every((c) => /Max-Age=0/i.test(c))).toBe(true);
  });
});

it("revokes the login on logout even after the access token has run out", async () => {
  api.mockImplementation(async (url) => (url.endsWith("/auth/refresh") ? json(pair("9")) : json({ revoked: 2 })));
  const r = await logout(req("/api/session", { method: "DELETE", headers: own, cookies: { nexus_rt: "token-9" } }));
  expect(await r.json()).toEqual({ status: "logged_out", revoked: true });
  const [, init] = api.mock.calls.at(-1)!;
  expect(init.body).toBe(JSON.stringify({ refresh_token: "refresh-9" }));
});

describe("the API proxy", () => {
  it("adds the token and keeps the query", async () => {
    api.mockResolvedValue(json({ data: 1 }));
    const r = await GET(req("/api/nexus/kpis?market=Europe", { cookies: { nexus_at: "tok", nexus_rt: "r" } }), ctx("kpis"));
    expect(r.status).toBe(200);
    const [url, init] = api.mock.calls[0];
    expect(url).toBe("http://127.0.0.1:8001/api/v1/kpis?market=Europe");
    expect((init.headers as Record<string, string>).authorization).toBe("Bearer tok");
  });
  it("never exposes the token endpoints and cannot leave the API prefix", async () => {
    for (const p of ["auth/login", "auth/refresh", "auth/logout", "../docs", "a/../../x"]) expect((await GET(req("/api/nexus/x"), ctx(p))).status).toBe(404);
    expect(api).not.toHaveBeenCalled();
  });
  it("refuses writes from another site", async () => {
    for (const headers of [{ origin: "http://evil.test" }, { "sec-fetch-site": "cross-site", origin: SITE }, {}] as Record<string, string>[])
      expect((await POST(req("/api/nexus/alerts/1/resolve", { method: "POST", headers, cookies: { nexus_at: "a" }, body: "{}" }), ctx("alerts/1/resolve"))).status).toBe(403);
    expect(api).not.toHaveBeenCalled();
  });
  it("uses a refresh token once for many calls at the same time", async () => {
    api.mockImplementation(async (url) => (url.endsWith("/auth/refresh") ? json(pair("2")) : json({ data: 1 })));
    const all = await Promise.all(Array.from({ length: 8 }, () => GET(req("/api/nexus/kpis", { cookies: { nexus_rt: "shared-token" } }), ctx("kpis"))));
    expect(all.every((r) => r.status === 200)).toBe(true);
    expect(api.mock.calls.filter(([u]) => u.endsWith("/auth/refresh"))).toHaveLength(1);
    expect(all[0].headers.getSetCookie().join()).toContain("refresh-2");
  });
  it("refreshes after an expired token and tries once more", async () => {
    let n = 0;
    api.mockImplementation(async (url) => (url.endsWith("/auth/refresh") ? json(pair("3")) : ++n === 1 ? json({}, 401) : json({ data: "ok" })));
    const r = await GET(req("/api/nexus/kpis", { cookies: { nexus_at: "old", nexus_rt: "token-3" } }), ctx("kpis"));
    expect(await r.json()).toEqual({ data: "ok" });
  });
  it("ends the session when the refresh token is refused, but not when the API is down", async () => {
    api.mockResolvedValue(json({}, 401));
    const gone = await GET(req("/api/nexus/kpis", { cookies: { nexus_rt: "token-4" } }), ctx("kpis"));
    expect(gone.status).toBe(401);
    expect(gone.headers.getSetCookie()).toHaveLength(2);
    api.mockRejectedValue(new TypeError("refused"));
    const down = await GET(req("/api/nexus/kpis", { cookies: { nexus_rt: "token-5" } }), ctx("kpis"));
    expect(down.status).toBe(502);
    expect(down.headers.getSetCookie()).toEqual([]);
  });
});

it("sends visitors without a session to the login page and remembers where they were going", () => {
  const r = proxy(req("/alerts?alert=5"));
  expect(r.headers.get("location")).toBe(`${SITE}/login?next=%2Falerts%3Falert%3D5`);
  expect(proxy(req("/alerts", { cookies: { nexus_rt: "r" } })).headers.get("location")).toBeNull();
  expect(proxy(req("/login", { cookies: { nexus_rt: "r" } })).headers.get("location")).toBe(`${SITE}/`);
});

describe("what a page view and a forwarded call carry", () => {
  it("gives every page view its own script nonce and allows no inline script without it", () => {
    const csp = () => proxy(req("/login")).headers.get("content-security-policy")!;
    const [a, b] = [csp(), csp()];
    expect(a).toMatch(/script-src 'self' 'nonce-[A-Za-z0-9+/=]{20,}' 'strict-dynamic'/);
    expect(a.split("style-src")[0]).not.toContain("unsafe-inline");
    expect(a).not.toBe(b);
  });
  it("believes a visitor address only behind our own proxy, and then only the last one", async () => {
    const sent = async () => {
      api.mockImplementation(async () => json(pair("1")));
      await login(req("/api/session", { method: "POST", headers: { ...own, "x-forwarded-for": "6.6.6.6, 203.0.113.9" }, body: "{}" }));
      return new Headers(api.mock.calls.at(-1)![1].headers).get("x-forwarded-for");
    };
    expect(await sent()).toBeNull();
    vi.stubEnv("NEXUS_TRUST_PROXY", "1");
    expect(await sent()).toBe("203.0.113.9");
    vi.unstubAllEnvs();
  });
});
