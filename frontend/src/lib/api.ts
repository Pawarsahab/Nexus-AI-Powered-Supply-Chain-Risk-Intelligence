import type { Envelope } from "./types";

export type Params = Record<string, string | number | boolean | null | undefined | (string | number)[]>;

export class ApiError extends Error {
  constructor(
    public status: number,
    public code: string,
    message: string,
    public details: { field?: string; message?: string }[] = [],
    public requestId: string | null = null,
  ) {
    super(message);
    this.name = "ApiError";
  }
}

export function buildUrl(path: string, params?: Params): string {
  const q = new URLSearchParams();
  for (const [k, v] of Object.entries(params ?? {})) {
    if (v === null || v === undefined || v === "") continue;
    if (Array.isArray(v)) v.forEach((x) => q.append(k, String(x)));
    else q.set(k, String(v));
  }
  const s = q.toString();
  return `/api/nexus${path}${s ? `?${s}` : ""}`;
}

export async function toError(r: Response): Promise<ApiError> {
  type Body = { error?: { code?: string; message?: string; details?: { field?: string; message?: string }[] }; request_id?: string };
  const b = (await r.json().catch(() => ({}))) as Body;
  const wait = r.headers.get("retry-after");
  const details = b.error?.details ?? [];
  let msg = b.error?.message ?? `The server answered ${r.status}.`;
  if (r.status === 429) msg = `Too many requests. Try again in ${wait ?? "a few"} seconds.`;
  else if (r.status === 422 && details.length)
    msg = details.map((d) => [d.field, d.message].filter(Boolean).join(": ")).join("; ") || msg;
  return new ApiError(r.status, b.error?.code ?? "error", msg, details, b.request_id ?? r.headers.get("x-request-id"));
}

/** A full page load on purpose: it drops every cached answer of the user who is leaving. */
export function hardGo(url: string): void {
  window.location.assign(url);
}

export function leaveForLogin(): void {
  if (typeof window === "undefined" || window.location.pathname === "/login") return;
  const next = window.location.pathname + window.location.search;
  hardGo(`/login?ended=1&next=${encodeURIComponent(next)}`);
}

export async function request<T>(method: string, url: string, body?: unknown): Promise<T> {
  let r: Response;
  try {
    r = await fetch(url, {
      method,
      headers: body === undefined ? undefined : { "content-type": "application/json" },
      body: body === undefined ? undefined : JSON.stringify(body),
    });
  } catch {
    throw new ApiError(0, "network", "The site could not be reached. Check that the frontend server is running.");
  }
  if (r.status === 401 && url.startsWith("/api/nexus")) leaveForLogin();
  if (!r.ok) throw await toError(r);
  return (await r.json()) as T;
}

export const get = <T>(url: string) => request<T>("GET", url);
export const send = <T>(method: "POST" | "PUT" | "PATCH", path: string, body: unknown = {}) =>
  request<T>(method, `/api/nexus${path}`, body);
export const getData = async <T>(path: string, params?: Params) => (await get<Envelope<T>>(buildUrl(path, params))).data;

/** Download a file the API produces (CSV export, PDF report). */
export async function download(method: "GET" | "POST", url: string, fallbackName: string, body?: unknown): Promise<void> {
  const r = await fetch(url, {
    method,
    headers: body === undefined ? undefined : { "content-type": "application/json" },
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  if (r.status === 401) leaveForLogin();
  if (!r.ok) throw await toError(r);
  const name = /filename="([^"]+)"/.exec(r.headers.get("content-disposition") ?? "")?.[1] ?? fallbackName;
  const a = document.createElement("a");
  a.href = URL.createObjectURL(await r.blob());
  a.download = name;
  a.click();
  setTimeout(() => URL.revokeObjectURL(a.href), 10_000);
}
