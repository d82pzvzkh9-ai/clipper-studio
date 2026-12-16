"use client";

import { useCallback, useEffect, useState } from "react";

const TOKEN_KEY = "clipper.token";

export function getToken(): string | null {
  if (typeof window === "undefined") return null;
  return window.localStorage.getItem(TOKEN_KEY);
}

export function setToken(token: string | null) {
  if (token) window.localStorage.setItem(TOKEN_KEY, token);
  else window.localStorage.removeItem(TOKEN_KEY);
}

export class ApiError extends Error {
  status: number;
  constructor(status: number, message: string) {
    super(message);
    this.status = status;
  }
}

export async function api<T = unknown>(path: string, init: RequestInit & { json?: unknown } = {}): Promise<T> {
  const headers = new Headers(init.headers);
  const token = getToken();
  if (token) headers.set("Authorization", `Bearer ${token}`);
  let body = init.body;
  if (init.json !== undefined) {
    headers.set("Content-Type", "application/json");
    body = JSON.stringify(init.json);
  }
  const res = await fetch(path, { ...init, headers, body });
  if (res.status === 401) {
    if (typeof window !== "undefined" && !window.location.pathname.startsWith("/login")) {
      // eslint-disable-next-line @next/next/no-location-assign-relative-destination -- full reload after session expiry
      window.location.assign("/login");
    }
    throw new ApiError(401, "Not signed in");
  }
  if (!res.ok) {
    let msg = res.statusText;
    try {
      const data = await res.json();
      msg = typeof data.detail === "string" ? data.detail : JSON.stringify(data.detail ?? data);
    } catch {}
    throw new ApiError(res.status, msg);
  }
  if (res.status === 204) return undefined as T;
  return (await res.json()) as T;
}

/** Media URL usable in <video>/<img> (token passed as query since tags cannot send headers). */
export function mediaUrl(key?: string | null): string | undefined {
  if (!key) return undefined;
  const token = getToken();
  return `/api/media?key=${encodeURIComponent(key)}${token ? `&token=${encodeURIComponent(token)}` : ""}`;
}

/** Fetch + optional polling. Returns data, error, loading, reload. */
export function useApi<T>(path: string | null, opts: { poll?: number } = {}) {
  const [data, setData] = useState<T | undefined>(undefined);
  const [error, setError] = useState<string | null>(null);
  const [settled, setSettled] = useState<string | null>(null);
  const [tick, setTick] = useState(0);
  const reload = useCallback(() => setTick((t) => t + 1), []);

  useEffect(() => {
    if (!path) return;
    let alive = true;
    const run = async () => {
      try {
        const d = await api<T>(path);
        if (alive) { setData(d); setError(null); }
      } catch (e) {
        if (alive) setError(e instanceof Error ? e.message : String(e));
      } finally {
        if (alive) setSettled(path);
      }
    };
    run();
    const id = opts.poll ? window.setInterval(run, opts.poll) : undefined;
    return () => { alive = false; if (id) window.clearInterval(id); };
  }, [path, opts.poll, tick]);

  return { data, error, loading: !!path && settled !== path, reload, setData };
}

export function fmtTime(s?: number | null): string {
  if (s == null || Number.isNaN(s)) return "–";
  const h = Math.floor(s / 3600);
  const m = Math.floor((s % 3600) / 60);
  const sec = Math.floor(s % 60);
  const t = `${m.toString().padStart(h ? 2 : 1, "0")}:${sec.toString().padStart(2, "0")}`;
  return h ? `${h}:${t}` : t;
}

export function fmtDate(iso?: string | null): string {
  if (!iso) return "–";
  const d = new Date(iso);
  return d.toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" });
}

export function fmtNum(n?: number | null): string {
  if (n == null) return "–";
  return new Intl.NumberFormat(undefined, { notation: n > 9999 ? "compact" : "standard" }).format(n);
}
