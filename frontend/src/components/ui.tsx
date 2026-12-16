"use client";

import Link from "next/link";
import type { ReactNode } from "react";

export function cx(...c: (string | false | null | undefined)[]) {
  return c.filter(Boolean).join(" ");
}

export function PageHeader({ title, subtitle, actions }: { title: string; subtitle?: ReactNode; actions?: ReactNode }) {
  return (
    <div className="mb-8 flex flex-wrap items-end justify-between gap-4">
      <div>
        <h1 className="text-2xl font-semibold tracking-tight text-ink-100">{title}</h1>
        {subtitle && <p className="mt-1 text-sm text-ink-400">{subtitle}</p>}
      </div>
      {actions && <div className="flex flex-wrap items-center gap-2">{actions}</div>}
    </div>
  );
}

export function Card({ children, className, title, actions }: { children: ReactNode; className?: string; title?: ReactNode; actions?: ReactNode }) {
  return (
    <section className={cx("rounded-2xl border border-ink-800 bg-ink-900/70 p-5", className)}>
      {(title || actions) && (
        <div className="mb-4 flex items-center justify-between gap-3">
          {title && <h2 className="text-sm font-medium text-ink-300">{title}</h2>}
          {actions}
        </div>
      )}
      {children}
    </section>
  );
}

export function Stat({ label, value, hint, href }: { label: string; value: ReactNode; hint?: ReactNode; href?: string }) {
  const inner = (
    <div className="rounded-2xl border border-ink-800 bg-ink-900/70 p-5 transition hover:border-ink-700">
      <div className="text-xs uppercase tracking-wider text-ink-500">{label}</div>
      <div className="mt-2 text-3xl font-semibold tabular-nums text-ink-100">{value}</div>
      {hint && <div className="mt-1 text-xs text-ink-400">{hint}</div>}
    </div>
  );
  return href ? <Link href={href}>{inner}</Link> : inner;
}

const TONES: Record<string, string> = {
  green: "bg-emerald-400/10 text-emerald-300 ring-emerald-400/20",
  red: "bg-rose-400/10 text-rose-300 ring-rose-400/20",
  amber: "bg-amber-400/10 text-amber-300 ring-amber-400/20",
  blue: "bg-sky-400/10 text-sky-300 ring-sky-400/20",
  gray: "bg-ink-700/40 text-ink-300 ring-ink-700",
  accent: "bg-accent/10 text-accent ring-accent/25",
};

const STATUS_TONE: Record<string, string> = {
  running: "accent", ready: "green", valid: "green", passed: "green", published: "green", succeeded: "green", analyzed: "green",
  selected: "accent", package_ready: "green", draft_ready: "green", active: "green",
  blocked: "amber", paused: "amber", publish_blocking: "amber", warning: "amber", queued: "gray", pending: "gray", candidate: "gray",
  draft: "gray", none: "gray", ended: "gray", duplicate: "gray", superseded: "gray", cancelled: "gray",
  failed: "red", dead: "red", rejected: "red", error: "red", expired: "red",
  rendering: "blue", qc: "blue", ingesting: "blue", transcribing: "blue", analyzing: "blue", uploading: "blue", processing: "blue",
  ingested: "blue", transcribed: "blue",
};

export function Badge({ children, tone }: { children: ReactNode; tone?: string }) {
  const t = tone ?? (typeof children === "string" ? STATUS_TONE[children] : undefined) ?? "gray";
  return (
    <span className={cx("inline-flex items-center gap-1 rounded-full px-2 py-0.5 text-xs font-medium ring-1 ring-inset", TONES[t])}>
      {typeof children === "string" ? children.replace(/_/g, " ") : children}
    </span>
  );
}

export function Button({ children, onClick, variant = "secondary", disabled, type = "button", className, title }: {
  children: ReactNode; onClick?: () => void; variant?: "primary" | "secondary" | "ghost" | "danger"; disabled?: boolean;
  type?: "button" | "submit"; className?: string; title?: string;
}) {
  const v = {
    primary: "bg-accent text-ink-950 hover:bg-accent-dim",
    secondary: "bg-ink-800 text-ink-100 hover:bg-ink-700 ring-1 ring-inset ring-ink-700",
    ghost: "text-ink-300 hover:bg-ink-800 hover:text-ink-100",
    danger: "bg-rose-500/10 text-rose-300 ring-1 ring-inset ring-rose-500/30 hover:bg-rose-500/20",
  }[variant];
  return (
    <button type={type} title={title} disabled={disabled} onClick={onClick}
      className={cx("inline-flex items-center justify-center gap-2 rounded-xl px-3.5 py-2 text-sm font-medium transition disabled:cursor-not-allowed disabled:opacity-40", v, className)}>
      {children}
    </button>
  );
}

export function LinkButton({ href, children, variant = "secondary" }: { href: string; children: ReactNode; variant?: "primary" | "secondary" }) {
  const v = variant === "primary" ? "bg-accent text-ink-950 hover:bg-accent-dim" : "bg-ink-800 text-ink-100 hover:bg-ink-700 ring-1 ring-inset ring-ink-700";
  return <Link href={href} className={cx("inline-flex items-center gap-2 rounded-xl px-3.5 py-2 text-sm font-medium transition", v)}>{children}</Link>;
}

export function Empty({ title, children }: { title: string; children?: ReactNode }) {
  return (
    <div className="rounded-2xl border border-dashed border-ink-700 p-10 text-center">
      <div className="text-sm font-medium text-ink-300">{title}</div>
      {children && <div className="mt-2 text-sm text-ink-500">{children}</div>}
    </div>
  );
}

export function ErrorBox({ error }: { error?: string | null }) {
  if (!error) return null;
  return <div className="mb-4 rounded-xl border border-rose-500/30 bg-rose-500/10 px-4 py-3 text-sm text-rose-200">{error}</div>;
}

export function Notice({ children, tone = "amber" }: { children: ReactNode; tone?: "amber" | "blue" | "green" }) {
  const t = { amber: "border-amber-400/25 bg-amber-400/5 text-amber-100", blue: "border-sky-400/25 bg-sky-400/5 text-sky-100", green: "border-emerald-400/25 bg-emerald-400/5 text-emerald-100" }[tone];
  return <div className={cx("rounded-xl border px-4 py-3 text-sm", t)}>{children}</div>;
}

export function Field({ label, children, hint }: { label: string; children: ReactNode; hint?: ReactNode }) {
  return (
    <label className="block">
      <span className="mb-1.5 block text-xs font-medium text-ink-400">{label}</span>
      {children}
      {hint && <span className="mt-1 block text-xs text-ink-500">{hint}</span>}
    </label>
  );
}

export const inputCls =
  "w-full rounded-xl border border-ink-700 bg-ink-950 px-3 py-2 text-sm text-ink-100 placeholder:text-ink-500 focus:border-accent/60 focus:outline-none";

export function ScoreBar({ value, max = 10 }: { value: number; max?: number }) {
  const pct = Math.max(0, Math.min(100, (value / max) * 100));
  const color = value >= 8 ? "bg-accent" : value >= 6 ? "bg-emerald-400/80" : value >= 4 ? "bg-amber-400/80" : "bg-rose-400/80";
  return (
    <div className="h-1.5 w-full overflow-hidden rounded-full bg-ink-800">
      <div className={cx("h-full rounded-full", color)} style={{ width: `${pct}%` }} />
    </div>
  );
}

export function Progress({ value }: { value: number }) {
  return (
    <div className="h-1 w-full overflow-hidden rounded-full bg-ink-800">
      <div className="h-full rounded-full bg-accent transition-all" style={{ width: `${Math.round(value * 100)}%` }} />
    </div>
  );
}

export function Table({ head, children }: { head: ReactNode[]; children: ReactNode }) {
  return (
    <div className="scroll-thin overflow-x-auto">
      <table className="w-full text-left text-sm">
        <thead>
          <tr className="border-b border-ink-800 text-xs uppercase tracking-wider text-ink-500">
            {head.map((h, i) => <th key={i} className="px-3 py-2 font-medium">{h}</th>)}
          </tr>
        </thead>
        <tbody className="divide-y divide-ink-800/70">{children}</tbody>
      </table>
    </div>
  );
}

export function Td({ children, className }: { children?: ReactNode; className?: string }) {
  return <td className={cx("px-3 py-2.5 align-middle", className)}>{children}</td>;
}

export function Tabs({ tabs, value, onChange }: { tabs: { id: string; label: ReactNode }[]; value: string; onChange: (id: string) => void }) {
  return (
    <div className="mb-6 flex gap-1 overflow-x-auto border-b border-ink-800">
      {tabs.map((t) => (
        <button key={t.id} onClick={() => onChange(t.id)}
          className={cx("-mb-px whitespace-nowrap border-b-2 px-3 py-2 text-sm transition",
            value === t.id ? "border-accent text-ink-100" : "border-transparent text-ink-400 hover:text-ink-200")}>
          {t.label}
        </button>
      ))}
    </div>
  );
}

export const PLATFORM_LABEL: Record<string, string> = { tiktok: "TikTok", instagram: "Instagram Reels", youtube: "YouTube Shorts" };
