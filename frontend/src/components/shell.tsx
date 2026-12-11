"use client";

import {
  Activity, BellRing, Boxes, ChartNoAxesCombined, ClipboardCheck, FlaskConical, Factory, Gauge, LayoutDashboard, LogOut, Menu, MessagesSquare, Moon,
  Settings, Sun, Truck, Waypoints, Workflow, X, type LucideIcon,
} from "lucide-react";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { useState, type ReactNode } from "react";
import { hardGo, request } from "@/lib/api";
import { useApi, useFilters, useMe, useTheme } from "@/lib/hooks";
import { can, PRIMARY, ROLE_LABEL } from "@/lib/roles";
import { cx, ErrorNote, ToastProvider } from "./ui";

const PAGES: { href: string; label: string; icon: LucideIcon }[] = [
  { href: "/", label: "Overview", icon: LayoutDashboard },
  { href: "/shipments", label: "Shipments", icon: Truck },
  { href: "/suppliers", label: "Suppliers", icon: Factory },
  { href: "/network", label: "Network", icon: Waypoints },
  { href: "/forecasting", label: "Forecasting", icon: ChartNoAxesCombined },
  { href: "/inventory", label: "Inventory", icon: Boxes },
  { href: "/optimization", label: "Optimization", icon: Workflow },
  { href: "/scenarios", label: "Scenarios", icon: FlaskConical },
  { href: "/analyst", label: "AI analyst", icon: MessagesSquare },
  { href: "/alerts", label: "Alerts", icon: BellRing },
  { href: "/approvals", label: "Approvals", icon: ClipboardCheck },
  { href: "/models", label: "Models", icon: Activity },
  { href: "/monitoring", label: "Monitoring", icon: Gauge },
  { href: "/settings", label: "Settings", icon: Settings },
];

function ThemeButton() {
  const dark = useTheme() === "dark";
  const flip = () => {
    const t = dark ? "light" : "dark";
    document.documentElement.dataset.theme = t;
    try {
      localStorage.setItem("nexus-theme", t);
    } catch {
      /* the choice lasts for this page only */
    }
  };
  return (
    <button type="button" onClick={flip} className="rounded p-1.5 text-rail-ink-2 hover:bg-rail-active hover:text-rail-ink" aria-label={dark ? "Use light theme" : "Use dark theme"}>
      {dark ? <Sun size={16} aria-hidden /> : <Moon size={16} aria-hidden />}
    </button>
  );
}

export function Shell({ children }: { children: ReactNode }) {
  const path = usePathname();
  const { query } = useFilters();
  const { user, error } = useMe();
  const alerts = useApi<{ severity: string; n: number }[]>("/alerts/summary");
  const [open, setOpen] = useState(false);
  const urgent = alerts.data?.filter((a) => a.severity === "critical" || a.severity === "high").reduce((s, a) => s + a.n, 0) ?? 0;
  const mine = user ? PRIMARY[user.role] : [];
  const pages = PAGES.filter((p) => p.href !== "/monitoring" || can(user?.role, "monitoring"));
  const yours = pages.filter((p) => mine.includes(p.href));
  const rest = pages.filter((p) => !mine.includes(p.href));

  const logout = async () => {
    await request("DELETE", "/api/session").catch(() => {});
    hardGo("/login");
  };

  const link = ({ href, label, icon: Icon }: (typeof PAGES)[number]) => {
    const on = href === "/" ? path === "/" : path.startsWith(href);
    return (
      <li key={href}>
        <Link
          href={query ? `${href}?${query}` : href}
          aria-current={on ? "page" : undefined}
          onClick={() => setOpen(false)}
          className={cx("flex items-center gap-2.5 rounded-md px-2.5 py-1.5 text-[13.5px]", on ? "bg-rail-active font-medium text-rail-ink" : "text-rail-ink-2 hover:text-rail-ink")}
        >
          <Icon size={16} aria-hidden />
          <span className="flex-1">{label}</span>
          {href === "/alerts" && urgent > 0 && (
            <span className="rounded bg-[var(--crit)] px-1.5 text-xs font-medium text-white tabular-nums">
              {urgent}<span className="sr-only"> high or critical</span>
            </span>
          )}
        </Link>
      </li>
    );
  };

  return (
    <ToastProvider>
      <a href="#main" className="sr-only focus:not-sr-only focus:fixed focus:top-2 focus:left-2 focus:z-50 focus:rounded focus:bg-surface focus:px-3 focus:py-2">Skip to content</a>
      <div className="lg:grid lg:grid-cols-[208px_minmax(0,1fr)]">
        <div className="flex items-center justify-between bg-rail px-4 py-2 text-rail-ink lg:hidden">
          <span className="font-semibold">NEXUS</span>
          <button type="button" className="rounded p-1.5" aria-expanded={open} aria-controls="nav" onClick={() => setOpen(!open)} aria-label={open ? "Close menu" : "Open menu"}>
            {open ? <X size={18} aria-hidden /> : <Menu size={18} aria-hidden />}
          </button>
        </div>
        <div id="nav" className={cx("flex-col bg-rail text-rail-ink lg:sticky lg:top-0 lg:flex lg:h-dvh", open ? "flex" : "hidden")}>
          <div className="hidden px-4 pt-4 pb-3 lg:block">
            <div className="text-[17px] font-semibold">NEXUS</div>
            <div className="text-xs text-rail-ink-2">Supply chain risk</div>
          </div>
          <nav aria-label="Main" className="flex-1 space-y-4 overflow-y-auto px-2 py-2">
            {yours.length > 0 && (
              <div>
                <h2 className="px-2.5 pb-1 text-xs text-rail-ink-2">Your work</h2>
                <ul className="space-y-0.5">{yours.map(link)}</ul>
              </div>
            )}
            <div>
              {yours.length > 0 && <h2 className="px-2.5 pb-1 text-xs text-rail-ink-2">Everything else</h2>}
              <ul className="space-y-0.5">{rest.map(link)}</ul>
            </div>
          </nav>
          <div className="flex items-center gap-1 border-t border-rail-active px-3 py-2.5">
            <div className="min-w-0 flex-1">
              <div className="truncate text-[13px] font-medium" title={user?.email}>{user ? (user.full_name ?? user.email) : "…"}</div>
              <div className="text-xs text-rail-ink-2">{user ? ROLE_LABEL[user.role] : ""}</div>
            </div>
            <ThemeButton />
            <button type="button" onClick={() => void logout()} aria-label="Log out" className="rounded p-1.5 text-rail-ink-2 hover:bg-rail-active hover:text-rail-ink">
              <LogOut size={16} aria-hidden />
            </button>
          </div>
        </div>
        <main id="main" className="min-w-0 px-4 py-5 lg:px-6">
          <p className="mb-3 text-xs text-ink-3">
            The data ends in January 2018. &ldquo;Now&rdquo; on every page means 29 January 2018.
          </p>
          {error && error.status !== 401 && <div className="mb-4"><ErrorNote error={error} /></div>}
          {children}
        </main>
      </div>
    </ToastProvider>
  );
}
