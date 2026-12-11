const num = (d: number) => new Intl.NumberFormat("en-US", { maximumFractionDigits: d });
const DASH = "–";
type N = number | null | undefined;
const ok = (v: N): v is number => typeof v === "number" && Number.isFinite(v);

export const int = (v: N) => (ok(v) ? num(0).format(v) : DASH);
export const dec = (v: N, d = 1) => (ok(v) ? num(d).format(v) : DASH);
/** A share between 0 and 1 as a percentage. */
export const share = (v: N, d = 1) => (ok(v) ? `${num(d).format(v * 100)}%` : DASH);
/** A model's probability. It is never rounded to a certainty the model did not claim. */
export const prob = (v: N) => (ok(v) ? (v < 1 && v >= 0.9995 ? ">99.9%" : v > 0 && v < 0.0005 ? "<0.1%" : share(v)) : DASH);
/** A value that is already a percentage. */
export const pct = (v: N, d = 1) => (ok(v) ? `${num(d).format(v)}%` : DASH);
export const compact = (v: N) =>
  ok(v) ? new Intl.NumberFormat("en-US", { notation: "compact", maximumFractionDigits: 1 }).format(v) : DASH;
export const usd = (v: N) =>
  ok(v)
    ? Math.abs(v) >= 10_000
      ? `$${compact(v)}`.replace("$-", "-$")
      : new Intl.NumberFormat("en-US", { style: "currency", currency: "USD", maximumFractionDigits: Math.abs(v) < 100 ? 2 : 0 }).format(v)
    : DASH;
export const signed = (v: N, f: (x: number) => string) => (ok(v) ? `${v > 0 ? "+" : ""}${f(v)}` : DASH);

/** Dates from the API are calendar dates; show them as written, whatever the viewer's time zone. */
export function day(v: string | null | undefined): string {
  if (!v) return DASH;
  const d = new Date(`${v.slice(0, 10)}T00:00:00Z`);
  return Number.isNaN(d.getTime())
    ? v
    : d.toLocaleDateString("en-GB", { day: "numeric", month: "short", year: "numeric", timeZone: "UTC" });
}
export function month(v: string | null | undefined): string {
  return v ? new Date(`${v.slice(0, 10)}T00:00:00Z`).toLocaleDateString("en-GB", { month: "short", year: "2-digit", timeZone: "UTC" }) : DASH;
}
/** Timestamps (when something was logged) in the viewer's own time zone. */
export function stamp(v: string | null | undefined): string {
  return v ? new Date(v).toLocaleString("en-GB", { day: "numeric", month: "short", year: "numeric", hour: "2-digit", minute: "2-digit" }) : DASH;
}

const WORDS: Record<string, string> = {
  otd: "On-time delivery", otd_pct: "On-time delivery", psi: "PSI", wape: "WAPE", po: "PO", roc_auc: "ROC AUC", pr_auc: "PR AUC",
  ece: "Calibration error (ECE)", f1: "F1", price_cv: "Price variation (CV)", mean_delay_days: "Mean delay (days)",
  fill_rate: "Fill rate", defect_rate: "Defect rate", disruption_rate: "Disruption rate", not_served: "Not served",
  lightgbm: "LightGBM", sarima: "SARIMA", mae: "MAE", rmse: "RMSE", ok: "OK", dc: "DC", id: "ID",
};
/** "supplier_concentration" becomes "Supplier concentration". */
export function words(k: string | null | undefined): string {
  if (!k) return DASH;
  if (WORDS[k]) return WORDS[k];
  const s = k.replace(/_/g, " ");
  return s.charAt(0).toUpperCase() + s.slice(1);
}

/** Supplier names repeat their code ("Supplier S-115 (Golf, fictional)"); this keeps the rest. */
export const supplierNote = (name: string) => /\(([^)]+)\)\s*$/.exec(name)?.[1] ?? name;

export function kpiValue(v: N, unit: string): { value: string; unit: string } {
  if (!ok(v)) return { value: DASH, unit: "" };
  if (unit === "%") return { value: `${dec(v, Math.abs(v) < 1 ? 2 : 1)}%`, unit: "" };
  if (unit === "USD") return { value: usd(v), unit: "" };
  if (unit.startsWith("index")) return { value: dec(v, unit.includes("0-1") && !unit.includes("100") ? 2 : 1), unit: unit.replace("index ", "of ").replace("0-", "") };
  return { value: Number.isInteger(v) ? int(v) : dec(v, 1), unit };
}

export type Origin = "real" | "synthetic" | "derived" | "mixed" | "config";
const ORIGINS: Origin[] = ["real", "synthetic", "derived", "mixed"];
/** The API describes origin as a word, a sentence or a map; this finds the labels that apply (FR-P-4). */
export function origins(v: unknown): Origin[] {
  const s = (typeof v === "string" ? v : JSON.stringify(v ?? "")).toLowerCase();
  if (s === "config" || s === '"config"') return ["config"];
  return ORIGINS.filter((o) => new RegExp(`\\b${o}\\b`).test(s));
}
export function originDetail(v: unknown): string {
  if (typeof v === "string") return v;
  if (v && typeof v === "object" && !Array.isArray(v))
    return Object.entries(v).map(([k, x]) => `${words(k)}: ${Array.isArray(x) ? x.join(", ") : String(x)}`).join("\n");
  return "";
}
