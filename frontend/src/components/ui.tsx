"use client";

import { AlertOctagon, AlertTriangle, CircleAlert, CircleCheck, Info, RefreshCw, X } from "lucide-react";
import { createContext, useCallback, useContext, useEffect, useId, useRef, useState, type ReactNode } from "react";
import { ApiError } from "@/lib/api";
import { originDetail, origins, words, type Origin } from "@/lib/format";
import type { Severity } from "@/lib/types";

export const cx = (...c: (string | false | null | undefined)[]) => c.filter(Boolean).join(" ");

/* ------------------------------------------------------------------ labels: risk, status, origin */

const RISK = {
  low: { icon: CircleCheck, cls: "bg-good-wash text-good-ink" },
  medium: { icon: CircleAlert, cls: "bg-warn-wash text-warn-ink" },
  high: { icon: AlertTriangle, cls: "bg-serious-wash text-serious-ink" },
  critical: { icon: AlertOctagon, cls: "bg-crit-wash text-crit-ink" },
} as const;

/** Risk always shows an icon shape and a word, never colour alone (NFR-USE-3). */
export function Risk({ level, children }: { level: Severity | "none" | null | undefined; children?: ReactNode }) {
  if (level === "none") return <Tag>No loss</Tag>;
  if (!level || !(level in RISK)) return <span className="text-ink-3">–</span>;
  const { icon: Icon, cls } = RISK[level];
  return (
    <span className={cx("inline-flex items-center gap-1 rounded px-1.5 py-0.5 text-xs font-medium whitespace-nowrap", cls)}>
      <Icon size={12} aria-hidden />
      {words(level)}
      {children}
    </span>
  );
}

const TONE = {
  good: "bg-good-wash text-good-ink",
  warn: "bg-warn-wash text-warn-ink",
  bad: "bg-crit-wash text-crit-ink",
  plain: "bg-sunken text-ink-2",
  accent: "bg-accent-wash text-accent",
} as const;
export type ToneName = keyof typeof TONE;
export function Tag({ tone = "plain", children, title }: { tone?: ToneName; children: ReactNode; title?: string }) {
  return (
    <span title={title} className={cx("inline-flex items-center rounded px-1.5 py-0.5 text-xs font-medium whitespace-nowrap", TONE[tone])}>
      {children}
    </span>
  );
}

const STATUS_TONE: Record<string, ToneName> = {
  OPTIMAL: "good", FEASIBLE: "good", INFEASIBLE: "bad", production: "good", approved: "good", resolved: "good", ok: "good",
  answered: "good", open: "warn", pending: "warn", proposed: "warn", reorder: "warn", rejected: "bad", failed: "bad", error: "bad",
  acknowledged: "accent", keep: "good", investigate: "warn", retrain: "bad", stop_using: "bad", watch: "warn", act: "bad", pass: "good", partly: "warn", fail: "bad",
};
export const Status = ({ value }: { value: string | null | undefined }) =>
  value ? <Tag tone={STATUS_TONE[value] ?? "plain"}>{value === value.toUpperCase() ? value.charAt(0) + value.slice(1).toLowerCase() : words(value)}</Tag> : <>–</>;

const ORIGIN: Record<Origin, { mark: string; tip: string }> = {
  real: { mark: "●", tip: "From the real DataCo order data" },
  synthetic: { mark: "○", tip: "Generated for this project; does not describe real companies" },
  derived: { mark: "◐", tip: "Computed from the data by a model, rule or solver" },
  mixed: { mark: "◑", tip: "Combines real and synthetic data" },
  config: { mark: "◇", tip: "Read from a configuration file" },
};
/** Where the figures come from (FR-P-4). */
export function OriginTag({ origin }: { origin: unknown }) {
  const found = origins(origin);
  if (!found.length) return null;
  const detail = originDetail(origin);
  const tip = [...found.map((o) => `${words(o)}: ${ORIGIN[o].tip}`), detail && !found.includes(detail as Origin) ? `\n${detail}` : ""]
    .filter(Boolean)
    .join("\n");
  return (
    <span title={tip} data-testid="origin" className="inline-flex shrink-0 items-center gap-1.5 text-xs text-ink-3">
      <span className="sr-only">Data source: </span>
      {found.map((o) => (
        <span key={o} className="inline-flex items-center gap-0.5">
          <span aria-hidden>{ORIGIN[o].mark}</span> {words(o)}
        </span>
      ))}
    </span>
  );
}

/* ------------------------------------------------------------------ page structure */

export function PageHeader({ title, children, actions }: { title: string; children?: ReactNode; actions?: ReactNode }) {
  useEffect(() => {
    document.title = `${title} · NEXUS`;
  }, [title]);
  return (
    <header className="mb-4 flex flex-wrap items-end justify-between gap-3">
      <div>
        <h1 className="text-[22px] leading-tight font-semibold">{title}</h1>
        {children && <p className="mt-1 max-w-[80ch] text-ink-2">{children}</p>}
      </div>
      {actions && <div className="flex flex-wrap items-center gap-2">{actions}</div>}
    </header>
  );
}

export function Panel({ title, sub, origin, actions, children, className, flush }: {
  title?: ReactNode; sub?: ReactNode; origin?: unknown; actions?: ReactNode; children: ReactNode; className?: string; flush?: boolean;
}) {
  const id = useId();
  return (
    <section aria-labelledby={title ? id : undefined} className={cx("flex min-w-0 flex-col rounded-lg border border-line bg-surface", className)}>
      {title && (
        <div className="flex flex-wrap items-start justify-between gap-x-4 gap-y-1 px-4 pt-3 pb-2">
          <div className="min-w-0">
            <h2 id={id} className="text-[15px] font-semibold">{title}</h2>
            {sub && <p className="max-w-[80ch] text-[13px] text-ink-2">{sub}</p>}
          </div>
          <div className="flex items-center gap-3">
            <OriginTag origin={origin} />
            {actions}
          </div>
        </div>
      )}
      <div className={cx("min-w-0 flex-1", !flush && "px-4 pb-4", !title && !flush && "pt-4")}>{children}</div>
    </section>
  );
}

/* ------------------------------------------------------------------ loading, empty and error (NFR-USE-2) */

export function Skeleton({ h = 160 }: { h?: number }) {
  return (
    <div role="status" className="pulse rounded-md bg-sunken" style={{ height: h }}>
      <span className="sr-only">Loading</span>
    </div>
  );
}
export function ErrorNote({ error, retry }: { error: Error | string; retry?: () => unknown }) {
  const msg = typeof error === "string" ? error : error.message;
  const id = error instanceof ApiError ? error.requestId : null;
  return (
    <div role="alert" className="flex flex-wrap items-center gap-3 rounded-md bg-crit-wash px-3 py-2 text-[13px] text-crit-ink">
      <CircleAlert size={16} aria-hidden className="shrink-0" />
      <span className="min-w-0 flex-1">
        {msg}
        {id && <span className="block font-mono text-[11px] opacity-80">Request {id}</span>}
      </span>
      {retry && (
        <button type="button" className="btn" onClick={() => void retry()}>
          <RefreshCw size={13} aria-hidden /> Try again
        </button>
      )}
    </div>
  );
}
export const Empty = ({ children }: { children: ReactNode }) => (
  <p className="rounded-md bg-sunken px-3 py-6 text-center text-[13px] text-ink-2">{children}</p>
);
export const Note = ({ children, tone = "plain" }: { children: ReactNode; tone?: "plain" | "warn" | "good" }) => (
  <div className={cx("flex gap-2 rounded-md px-3 py-2 text-[13px]", tone === "warn" ? "bg-warn-wash text-warn-ink" : tone === "good" ? "bg-good-wash text-good-ink" : "bg-sunken text-ink-2")}>
    <Info size={15} aria-hidden className="mt-0.5 shrink-0" />
    <div className="min-w-0">{children}</div>
  </div>
);

/** Shows the right state for one API call, then its content. */
export function Load<T>({ q, h, empty, children }: {
  q: { data?: T; error?: Error; loading: boolean; reload?: () => unknown }; h?: number; empty?: ReactNode; children: (d: T) => ReactNode;
}) {
  if (q.error && q.data === undefined) return <ErrorNote error={q.error} retry={q.reload} />;
  if (q.data === undefined) return <Skeleton h={h} />;
  if (empty && Array.isArray(q.data) && q.data.length === 0) return <Empty>{empty}</Empty>;
  return (
    <>
      {q.error && <div className="mb-2"><ErrorNote error={q.error} retry={q.reload} /></div>}
      {children(q.data)}
    </>
  );
}

/* ------------------------------------------------------------------ small pieces */

export function Facts({ items, cols = 2 }: { items: [ReactNode, ReactNode][]; cols?: 2 | 3 | 4 }) {
  return (
    <dl className={cx("grid grid-cols-2 gap-x-6 gap-y-3", cols === 3 && "md:grid-cols-3", cols === 4 && "md:grid-cols-4")}>
      {items.map(([k, v], i) => (
        <div key={i} className="min-w-0">
          <dt className="text-xs text-ink-3">{k}</dt>
          <dd className="font-medium break-words">{v}</dd>
        </div>
      ))}
    </dl>
  );
}

/** A bar for a value on a known scale, with the number beside it. */
export function Meter({ value, max = 100, label, tone = "var(--s1)" }: { value: number | null | undefined; max?: number; label: string; tone?: string }) {
  const w = value == null ? 0 : Math.max(0, Math.min(100, (100 * value) / max));
  return (
    <span className="inline-flex w-full min-w-24 items-center gap-2">
      <span className="h-1.5 flex-1 overflow-hidden rounded-full bg-sunken">
        <span className="block h-full rounded-full" style={{ width: `${w}%`, background: tone }} />
      </span>
      <span className="w-12 text-right tabular-nums">{label}</span>
    </span>
  );
}
export const riskTone = (r: Severity | "none" | null | undefined) =>
  ({ low: "var(--good)", medium: "var(--warn)", high: "var(--serious)", critical: "var(--crit)", none: "var(--muted-mark)" })[r ?? "none"];

export function Tabs<T extends string>({ value, onChange, items, label }: {
  value: T; onChange: (v: T) => void; items: { id: T; label: string }[]; label: string;
}) {
  return (
    <div role="group" aria-label={label} className="inline-flex flex-wrap gap-0.5 rounded-md border border-line bg-sunken p-0.5">
      {items.map((t) => (
        <button
          key={t.id}
          type="button"
          aria-pressed={value === t.id}
          onClick={() => onChange(t.id)}
          className={cx("rounded px-2.5 py-1 text-[13px] font-medium", value === t.id ? "bg-surface text-ink shadow-sm" : "text-ink-2 hover:text-ink")}
        >
          {t.label}
        </button>
      ))}
    </div>
  );
}

export function Labeled({ label, children, hint }: { label: string; children: ReactNode; hint?: string }) {
  return (
    <label className="flex flex-col gap-1 text-[13px]">
      <span className="font-medium">{label}</span>
      {children}
      {hint && <span className="text-xs text-ink-3">{hint}</span>}
    </label>
  );
}

/* ------------------------------------------------------------------ side panel and messages */

export function Drawer({ open, onClose, title, children }: { open: boolean; onClose: () => void; title: ReactNode; children: ReactNode }) {
  const ref = useRef<HTMLDialogElement>(null);
  const id = useId();
  useEffect(() => {
    const d = ref.current;
    if (!d) return;
    if (open && !d.open) d.showModal();
    if (!open && d.open) d.close();
  }, [open]);
  return (
    <dialog
      ref={ref}
      aria-labelledby={id}
      className="drawer w-full max-w-[560px] border-l border-line bg-surface text-ink"
      onClose={onClose}
      onClick={(e) => {
        if (e.target === ref.current) onClose();
      }}
    >
      {open && (
        <div className="flex min-h-full flex-col">
          <div className="sticky top-0 z-10 flex items-start justify-between gap-4 border-b border-line bg-surface px-5 py-3">
            <h2 id={id} className="text-base font-semibold">{title}</h2>
            <button type="button" className="btn btn-quiet px-2" onClick={onClose} aria-label="Close">
              <X size={16} aria-hidden />
            </button>
          </div>
          <div className="flex-1 space-y-5 px-5 py-4">{children}</div>
        </div>
      )}
    </dialog>
  );
}

const ToastCtx = createContext<(msg: string) => void>(() => {});
export const useToast = () => useContext(ToastCtx);
export function ToastProvider({ children }: { children: ReactNode }) {
  const [items, setItems] = useState<{ id: number; msg: string }[]>([]);
  const n = useRef(0);
  const push = useCallback((msg: string) => {
    const id = ++n.current;
    setItems((x) => [...x, { id, msg }]);
    setTimeout(() => setItems((x) => x.filter((t) => t.id !== id)), 5000);
  }, []);
  return (
    <ToastCtx.Provider value={push}>
      {children}
      <div role="status" aria-live="polite" className="fixed right-4 bottom-4 z-50 flex flex-col gap-2">
        {items.map((t) => (
          <div key={t.id} className="flex items-center gap-2 rounded-md bg-rail px-4 py-2.5 text-[13px] text-rail-ink shadow-lg">
            <CircleCheck size={15} aria-hidden /> {t.msg}
          </div>
        ))}
      </div>
    </ToastCtx.Provider>
  );
}
