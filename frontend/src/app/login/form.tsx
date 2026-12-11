"use client";

import { useSearchParams } from "next/navigation";
import { useState, type FormEvent } from "react";
import { ErrorNote, Labeled, Note } from "@/components/ui";
import { ApiError, hardGo, request } from "@/lib/api";
import { useAction } from "@/lib/hooks";

/** Only go to a page of this site after login. */
export function safeNext(v: string | null): string {
  return v && /^\/(?![/\\])/.test(v) && !v.startsWith("/login") ? v : "/";
}

export function LoginForm() {
  const sp = useSearchParams();
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const { busy, error, run } = useAction();
  const submit = async (e: FormEvent) => {
    e.preventDefault();
    const ok = await run(() =>
      request("POST", "/api/session", { email: email.trim(), password }).catch((err: unknown) => {
        // Keep what was typed when the login was not judged, for example when the API is busy or down.
        if (err instanceof ApiError && err.status === 401) setPassword("");
        throw err;
      }),
    );
    if (ok) hardGo(safeNext(sp.get("next")));
  };
  return (
    <form onSubmit={(e) => void submit(e)} className="w-full max-w-sm space-y-4">
      <h1 className="text-xl font-semibold">Log in</h1>
      {sp.get("ended") && !error && <Note>Your session ended. Log in to go back to where you were.</Note>}
      {error && <ErrorNote error={error} />}
      <Labeled label="Email">
        <input className="field h-10" type="email" autoComplete="username" required value={email} onChange={(e) => setEmail(e.target.value)} />
      </Labeled>
      <Labeled label="Password">
        <input className="field h-10" type="password" autoComplete="current-password" required value={password} onChange={(e) => setPassword(e.target.value)} />
      </Labeled>
      <button className="btn btn-primary h-10 w-full" disabled={busy}>{busy ? "Logging in" : "Log in"}</button>
      <p className="text-xs text-ink-3">An admin creates accounts, in Settings or with scripts/create_user.py.</p>
    </form>
  );
}
