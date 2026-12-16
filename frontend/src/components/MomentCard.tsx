"use client";

import Link from "next/link";
import { useState } from "react";
import { api, fmtTime } from "@/lib/api";
import type { Moment } from "@/lib/types";
import { Badge, Button, cx, ScoreBar } from "./ui";

export const SCORE_LABELS: Record<string, string> = {
  hook: "Hook", entertainment: "Entertainment", humor: "Humor", unexpectedness: "Unexpected", emotional_impact: "Emotion",
  context_clarity: "Context clarity", visual_interest: "Visual", retention: "Retention", campaign_suitability: "Campaign fit",
};

export default function MomentCard({ m, onChange, compact }: { m: Moment; onChange?: () => void; compact?: boolean }) {
  const [open, setOpen] = useState(!compact);
  const [start, setStart] = useState(m.start.toFixed(1));
  const [end, setEnd] = useState(m.end.toFixed(1));
  const [busy, setBusy] = useState(false);

  async function act(fn: () => Promise<unknown>) {
    setBusy(true);
    try { await fn(); onChange?.(); } catch (e) { alert(e instanceof Error ? e.message : String(e)); } finally { setBusy(false); }
  }

  return (
    <div className="rounded-2xl border border-ink-800 bg-ink-900/70 p-5">
      <div className="flex items-start justify-between gap-4">
        <div className="min-w-0">
          <div className="flex flex-wrap items-center gap-2">
            {m.rank && <span className="text-xs tabular-nums text-ink-500">#{m.rank}</span>}
            <h3 className="text-base font-medium text-ink-100">{m.title}</h3>
            <Badge>{m.status}</Badge>
            {m.category && <Badge tone="blue">{m.category.replace(/_/g, " ")}</Badge>}
            {m.edited_by_user && <Badge tone="gray">edited</Badge>}
          </div>
          <div className="mt-1 text-xs tabular-nums text-ink-500">
            <Link href={`/videos/${m.source_video_id}?t=${m.start}`} className="hover:text-ink-200">{fmtTime(m.start)} – {fmtTime(m.end)}</Link>
            {" "}· {(m.end - m.start).toFixed(1)}s {m.status_reason && <>· {m.status_reason}</>}
          </div>
        </div>
        <div className="text-right">
          <div className={cx("text-3xl font-semibold tabular-nums", m.overall >= 8 ? "text-accent" : m.overall >= 6.5 ? "text-ink-100" : "text-ink-400")}>{m.overall.toFixed(1)}</div>
          <div className="text-[11px] uppercase tracking-wider text-ink-500">overall</div>
        </div>
      </div>
      {m.hook && <p className="mt-3 text-sm text-ink-200">“{m.hook}”</p>}
      {compact && <button className="mt-2 text-xs text-ink-400 hover:text-ink-100" onClick={() => setOpen(!open)}>{open ? "Hide details" : "Show details"}</button>}
      {open && (
        <div className="mt-4 grid gap-5 md:grid-cols-2">
          <div className="space-y-3 text-sm">
            <div><div className="text-xs text-ink-500">Why it works</div><div className="text-ink-200">{m.reason}</div></div>
            <div><div className="text-xs text-ink-500">What happens</div><div className="text-ink-300">{m.description}</div></div>
            {m.context_notes && <div><div className="text-xs text-ink-500">Context</div><div className="text-ink-400">{m.context_notes}</div></div>}
            <div><div className="text-xs text-ink-500">Transcript</div><div className="max-h-32 overflow-y-auto text-ink-400 scroll-thin">{m.transcript}</div></div>
          </div>
          <div className="space-y-2">
            {Object.entries(SCORE_LABELS).map(([k, label]) => (
              <div key={k} className="grid grid-cols-[110px_1fr_24px] items-center gap-3 text-xs">
                <span className="text-ink-400">{label}</span>
                <ScoreBar value={m.scores[k] ?? 0} />
                <span className="text-right tabular-nums text-ink-300">{m.scores[k] ?? "–"}</span>
              </div>
            ))}
          </div>
        </div>
      )}
      {onChange && open && (
        <div className="mt-5 flex flex-wrap items-center gap-2 border-t border-ink-800 pt-4">
          <input className="w-20 rounded-lg border border-ink-700 bg-ink-950 px-2 py-1.5 text-xs tabular-nums" value={start} onChange={(e) => setStart(e.target.value)} />
          <span className="text-xs text-ink-500">to</span>
          <input className="w-20 rounded-lg border border-ink-700 bg-ink-950 px-2 py-1.5 text-xs tabular-nums" value={end} onChange={(e) => setEnd(e.target.value)} />
          <Button variant="ghost" disabled={busy} onClick={() => act(() => api(`/api/moments/${m.id}`, { method: "PATCH", json: { start: Number(start), end: Number(end) } }))}>Save timestamps</Button>
          <div className="flex-1" />
          {m.clip_id ? <Link href={`/clips/${m.clip_id}`} className="text-sm text-accent hover:underline">Open clip →</Link> : (
            <>
              {m.status !== "rejected" && <Button variant="ghost" disabled={busy} onClick={() => act(() => api(`/api/moments/${m.id}`, { method: "PATCH", json: { status: "rejected" } }))}>Reject</Button>}
              <Button variant="primary" disabled={busy} onClick={() => act(() => api(`/api/moments/${m.id}/select`, { method: "POST" }))}>Make clip</Button>
            </>
          )}
        </div>
      )}
    </div>
  );
}
