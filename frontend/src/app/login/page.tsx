import { Suspense } from "react";
import { LoginForm } from "./form";

export const metadata = { title: "Log in" };

export default function LoginPage() {
  return (
    <main className="grid min-h-dvh lg:grid-cols-[minmax(0,5fr)_minmax(0,6fr)]">
      <div className="flex flex-col justify-between bg-rail px-8 py-8 text-rail-ink lg:px-12 lg:py-12">
        <div className="text-lg font-semibold">NEXUS</div>
        <div className="hidden max-w-[44ch] lg:block">
          <p className="text-[26px] leading-snug font-medium text-balance">See which shipments, suppliers and stock are at risk, and what to do about it.</p>
          <p className="mt-4 text-rail-ink-2">
            Orders, dates and delivery results are real (DataCo, 2015 to January 2018). Suppliers, warehouses, carriers and stock are synthetic. Every
            page says which is which.
          </p>
        </div>
        <div className="hidden text-xs text-rail-ink-2 lg:block">Numbers come from the database, models and solvers, not from the language model.</div>
      </div>
      <div className="flex items-center justify-center px-6 py-12">
        <Suspense><LoginForm /></Suspense>
      </div>
    </main>
  );
}
