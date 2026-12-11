"use client";

import { usePathname, useRouter, useSearchParams } from "next/navigation";
import { useCallback, useEffect, useMemo, useState, useSyncExternalStore } from "react";
import useSWR, { mutate, type SWRConfiguration } from "swr";
import { ApiError, buildUrl, get, type Params } from "./api";
import type { Envelope, FilterOptions, User } from "./types";

const options: SWRConfiguration = {
  revalidateOnFocus: false,
  dedupingInterval: 5_000,
  keepPreviousData: true,
  // Try again only when that can help: not for a refused, invalid or missing item.
  shouldRetryOnError: (e: unknown) => e instanceof ApiError && (e.status === 0 || e.status === 502 || e.status === 503),
  errorRetryCount: 2,
};

/** One list or item from the API. Pass null as the path to wait. */
export function useApi<T>(path: string | null, params?: Params) {
  const r = useSWR<Envelope<T>, ApiError>(path === null ? null : buildUrl(path, params), get, options);
  return { data: r.data?.data, meta: r.data?.meta, error: r.error, loading: r.isLoading, stale: r.isValidating, reload: r.mutate };
}

/** Reload every list and item under these API paths after a change. */
export const refresh = (...paths: string[]) =>
  mutate((k) => typeof k === "string" && paths.some((p) => k.startsWith(`/api/nexus${p}`)));

export function useMe() {
  const r = useSWR<User, ApiError>("/api/nexus/auth/me", get, options);
  return { user: r.data, error: r.error };
}
export const useFilterOptions = () => useApi<FilterOptions>("/meta/filters").data;

export const FILTER_KEYS = [
  "date_from", "date_to", "market", "order_region", "shipping_mode", "customer_segment", "warehouse_id", "product_id",
  "supplier_id", "risk_category", "shipment_status",
] as const;
export type FilterKey = (typeof FILTER_KEYS)[number];
export type Filters = Partial<Record<FilterKey, string>>;

/** The global filters live in the address bar, so they follow the user between pages and can be shared as a link. */
export function useFilters() {
  const sp = useSearchParams();
  const router = useRouter();
  const path = usePathname();
  const filters = useMemo(() => {
    const f: Filters = {};
    for (const k of FILTER_KEYS) {
      const v = sp.get(k);
      if (v) f[k] = v;
    }
    return f;
  }, [sp]);
  const query = useMemo(() => new URLSearchParams(filters as Record<string, string>).toString(), [filters]);
  const set = useCallback(
    (patch: Record<string, string | null>) => {
      const q = new URLSearchParams(sp.toString());
      for (const [k, v] of Object.entries(patch)) {
        if (v) q.set(k, v);
        else q.delete(k);
      }
      const s = q.toString();
      router.replace(s ? `${path}?${s}` : path, { scroll: false });
    },
    [sp, router, path],
  );
  return { filters, query, set };
}

export function useDebounced<T>(value: T, ms = 300): T {
  const [v, setV] = useState(value);
  useEffect(() => {
    const t = setTimeout(() => setV(value), ms);
    return () => clearTimeout(t);
  }, [value, ms]);
  return v;
}

/** Re-renders charts when the theme changes, because SVG libraries read colours as values. */
function subscribeTheme(cb: () => void) {
  const o = new MutationObserver(cb);
  o.observe(document.documentElement, { attributes: true, attributeFilter: ["data-theme"] });
  return () => o.disconnect();
}
export const useTheme = () =>
  useSyncExternalStore(subscribeTheme, () => (document.documentElement.dataset.theme === "dark" ? "dark" : "light"), () => "light");

/** Runs a write, keeps its busy flag and turns a failure into text. */
export function useAction() {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<Error | null>(null);
  const run = useCallback(async <T,>(fn: () => Promise<T>): Promise<T | undefined> => {
    setBusy(true);
    setError(null);
    try {
      return await fn();
    } catch (e) {
      setError(e instanceof Error ? e : new Error("Something went wrong."));
      return undefined;
    } finally {
      setBusy(false);
    }
  }, []);
  return { busy, error, run, clear: () => setError(null) };
}
