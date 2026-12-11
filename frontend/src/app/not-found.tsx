import Link from "next/link";

export default function NotFound() {
  return (
    <main className="mx-auto max-w-md px-6 py-24">
      <h1 className="text-xl font-semibold">There is no page at this address</h1>
      <p className="mt-2 text-ink-2">The link may be out of date.</p>
      <Link href="/" className="btn mt-4">Go to the overview</Link>
    </main>
  );
}
