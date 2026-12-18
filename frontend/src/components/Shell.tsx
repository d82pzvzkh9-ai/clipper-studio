"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { useState, type ReactNode } from "react";
import { api, setToken, useApi } from "@/lib/api";
import type { Notification } from "@/lib/types";
import { cx } from "./ui";

const NAV = [
  { href: "/", label: "Overview", icon: "◎" },
  { href: "/campaigns", label: "Campaigns", icon: "▣" },
  { href: "/videos", label: "Video Library", icon: "▶" },
  { href: "/analysis", label: "AI Analysis", icon: "✦" },
  { href: "/moments", label: "Selected Moments", icon: "◆" },
  { href: "/clips", label: "Generated Clips", icon: "▤" },
  { href: "/approvals", label: "Goedkeuren", icon: "✓" },
  { href: "/publishing", label: "Publishing", icon: "↗" },
  { href: "/growth", label: "Growth Engine", icon: "↑" },
  { href: "/analytics", label: "Analytics", icon: "▲" },
  { href: "/rulebooks", label: "Campaign Rulebooks", icon: "§" },
  { href: "/settings", label: "Settings", icon: "⚙" },
];

export default function Shell({ children }: { children: ReactNode }) {
  const path = usePathname();
  const [open, setOpen] = useState(false);
  const bare = path === "/login";
  const { data: notes, reload } = useApi<Notification[]>(bare ? null : "/api/notifications", { poll: 15000 });
  if (bare) return <>{children}</>;
  const unread = (notes ?? []).filter((n) => !n.read);

  return (
    <div className="flex min-h-screen">
      <aside className="sticky top-0 hidden h-screen w-60 shrink-0 flex-col border-r border-ink-800 bg-ink-950 px-3 py-5 lg:flex">
        <Link href="/" className="mb-8 flex items-center gap-2 px-3">
          <span className="grid h-7 w-7 place-items-center rounded-lg bg-accent text-sm font-bold text-ink-950">C</span>
          <span className="text-sm font-semibold tracking-[0.18em] text-ink-100">CLIPPER STUDIO</span>
        </Link>
        <nav className="flex flex-1 flex-col gap-0.5">
          {NAV.map((n) => {
            const active = n.href === "/" ? path === "/" : path.startsWith(n.href);
            return (
              <Link key={n.href} href={n.href}
                className={cx("flex items-center gap-3 rounded-xl px-3 py-2 text-sm transition",
                  active ? "bg-ink-800 text-ink-100" : "text-ink-400 hover:bg-ink-900 hover:text-ink-200")}>
                <span className={cx("w-4 text-center text-xs", active ? "text-accent" : "text-ink-500")}>{n.icon}</span>
                {n.label}
              </Link>
            );
          })}
        </nav>
        <button onClick={() => {
          setToken(null);
          // eslint-disable-next-line @next/next/no-location-assign-relative-destination -- full reload clears cached state
          window.location.assign("/login");
        }}
          className="mt-4 rounded-xl px-3 py-2 text-left text-xs text-ink-500 hover:text-ink-300">Sign out</button>
      </aside>
      <div className="flex min-w-0 flex-1 flex-col">
        <header className="sticky top-0 z-20 flex h-14 items-center justify-between border-b border-ink-800 bg-ink-950/85 px-6 backdrop-blur">
          <div className="text-xs text-ink-500 lg:hidden">CLIPPER STUDIO</div>
          <div className="flex-1" />
          <div className="relative">
            <button onClick={() => setOpen(!open)} className="relative rounded-xl px-3 py-1.5 text-sm text-ink-300 hover:bg-ink-800">
              Notifications
              {unread.length > 0 && <span className="ml-2 rounded-full bg-accent px-1.5 text-xs font-semibold text-ink-950">{unread.length}</span>}
            </button>
            {open && (
              <div className="scroll-thin absolute right-0 mt-2 max-h-[70vh] w-96 overflow-y-auto rounded-2xl border border-ink-700 bg-ink-900 p-2 shadow-2xl">
                <div className="flex items-center justify-between px-2 py-1">
                  <span className="text-xs text-ink-400">Recent</span>
                  <button className="text-xs text-ink-400 hover:text-ink-100"
                    onClick={async () => { await api("/api/notifications/read", { method: "POST" }); reload(); }}>Mark all read</button>
                </div>
                {(notes ?? []).length === 0 && <div className="p-4 text-sm text-ink-500">Nothing yet.</div>}
                {(notes ?? []).map((n) => (
                  <Link key={n.id} href={n.link || (n.campaign_id ? `/campaigns/${n.campaign_id}` : "#")} onClick={() => setOpen(false)}
                    className={cx("block rounded-xl px-3 py-2 hover:bg-ink-800", !n.read && "bg-ink-850")}>
                    <div className="flex items-center gap-2 text-sm">
                      <span className={cx("h-1.5 w-1.5 rounded-full", n.level === "error" ? "bg-rose-400" : n.level === "warning" ? "bg-amber-400" : "bg-accent")} />
                      <span className="text-ink-100">{n.title}</span>
                    </div>
                    {n.body && <div className="mt-0.5 line-clamp-2 pl-3.5 text-xs text-ink-400">{n.body}</div>}
                    <div className="mt-0.5 pl-3.5 text-[11px] text-ink-500">{new Date(n.at).toLocaleString()}</div>
                  </Link>
                ))}
              </div>
            )}
          </div>
        </header>
        <nav className="flex gap-1 overflow-x-auto border-b border-ink-800 px-4 py-2 lg:hidden">
          {NAV.map((n) => (
            <Link key={n.href} href={n.href} className="whitespace-nowrap rounded-lg px-2.5 py-1 text-xs text-ink-300 hover:bg-ink-800">{n.label}</Link>
          ))}
        </nav>
        <main className="mx-auto w-full max-w-7xl flex-1 px-6 py-8">{children}</main>
      </div>
    </div>
  );
}
