"use client";

import { useState } from "react";
import { api, setToken } from "@/lib/api";
import { Button, ErrorBox, inputCls } from "@/components/ui";

export default function Login() {
  const [password, setPassword] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      const r = await api<{ token: string }>("/api/auth/login", { method: "POST", json: { password } });
      setToken(r.token);
      // eslint-disable-next-line @next/next/no-location-assign-relative-destination -- full reload clears cached state
      window.location.assign("/");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Login failed");
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="grid min-h-screen place-items-center px-6">
      <form onSubmit={submit} className="w-full max-w-sm rounded-2xl border border-ink-800 bg-ink-900/80 p-8">
        <div className="mb-8 flex items-center gap-2">
          <span className="grid h-8 w-8 place-items-center rounded-lg bg-accent font-bold text-ink-950">C</span>
          <span className="text-sm font-semibold tracking-[0.18em]">CLIPPER STUDIO</span>
        </div>
        <ErrorBox error={error} />
        <label className="mb-1.5 block text-xs text-ink-400" htmlFor="pw">Password</label>
        <input id="pw" type="password" autoFocus className={inputCls} value={password} onChange={(e) => setPassword(e.target.value)} />
        <Button type="submit" variant="primary" className="mt-6 w-full" disabled={busy || !password}>{busy ? "Signing in…" : "Sign in"}</Button>
      </form>
    </div>
  );
}
