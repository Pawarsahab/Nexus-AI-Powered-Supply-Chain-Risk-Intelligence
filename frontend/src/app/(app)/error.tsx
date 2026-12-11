"use client";

export default function PageError({ reset }: { error: Error; reset: () => void }) {
  return (
    <div role="alert" className="rounded-lg border border-line bg-surface p-6">
      <h1 className="text-lg font-semibold">This page stopped working</h1>
      <p className="mt-1 text-ink-2">The rest of NEXUS is fine. Reload this page to carry on.</p>
      <button type="button" className="btn mt-4" onClick={reset}>Reload this page</button>
    </div>
  );
}
