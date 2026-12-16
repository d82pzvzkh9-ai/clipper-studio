"use client";

import { useParams } from "next/navigation";
import { useEffect, useRef, useState } from "react";
import { api, fmtTime, mediaUrl, useApi } from "@/lib/api";
import type { Moment, Source } from "@/lib/types";
import MomentCard from "@/components/MomentCard";
import { Badge, Button, Card, Empty, PageHeader } from "@/components/ui";

type Signals = { loudness: number[]; events: { t: number; end: number; type: string }[]; scene_cuts: number[]; faces: [number, number][]; summary: string | null };
type Transcript = { provider: string; language: string; segments: { id: number; s: number; e: number; text: string }[]; word_count: number };

export default function VideoDetail() {
  const { id } = useParams<{ id: string }>();
  const { data: s, reload } = useApi<Source>(`/api/sources/${id}`, { poll: 6000 });
  const { data: tr } = useApi<Transcript>(s && ["transcribed", "analyzing", "analyzed"].includes(s.status) ? `/api/sources/${id}/transcript` : null);
  const { data: sig } = useApi<Signals>(s?.status === "analyzed" ? `/api/sources/${id}/signals` : null);
  const { data: moments, reload: reloadM } = useApi<Moment[]>(`/api/moments?source_video_id=${id}`, { poll: 10000 });
  const video = useRef<HTMLVideoElement>(null);
  const [t, setT] = useState(0);

  useEffect(() => {
    const q = new URLSearchParams(window.location.search).get("t");
    if (q && video.current) video.current.currentTime = Number(q);
  }, [s?.storage_key]);

  const seek = (sec: number) => { if (video.current) { video.current.currentTime = sec; video.current.play(); } };
  if (!s) return null;
  const dur = s.duration || 1;

  return (
    <>
      <PageHeader title={s.title} subtitle={<span className="flex items-center gap-2"><Badge>{s.status}</Badge>{fmtTime(s.duration)} · {s.width}×{s.height}
        {s.transcript_provider && <span className="text-ink-500">· transcript: {s.transcript_provider} ({s.language})</span>}</span>}
        actions={<>
          <Button variant="ghost" onClick={async () => { await api(`/api/sources/${id}/reprocess?stage=analyze`, { method: "POST" }); reload(); }}>Re-analyze</Button>
          <Button variant="ghost" onClick={async () => { if (confirm("Transcribe again? This costs transcription minutes.")) { await api(`/api/sources/${id}/reprocess?stage=transcribe`, { method: "POST" }); reload(); } }}>Re-transcribe</Button>
        </>} />
      {s.error && <div className="mb-4 rounded-xl bg-rose-500/10 px-4 py-3 text-sm text-rose-200">{s.error}</div>}
      <div className="grid gap-6 xl:grid-cols-5">
        <div className="space-y-4 xl:col-span-3">
          {s.storage_key ? (
            <video ref={video} src={mediaUrl(s.storage_key)} controls className="w-full rounded-2xl bg-black" onTimeUpdate={(e) => setT(e.currentTarget.currentTime)} />
          ) : <Empty title="File not available">{s.status === "deleted" ? "Deleted after the campaign licence ended." : "Not ingested yet."}</Empty>}
          <Card title="Timeline">
            <div className="relative h-24 w-full overflow-hidden rounded-lg bg-ink-850" onClick={(e) => {
              const r = e.currentTarget.getBoundingClientRect(); seek(((e.clientX - r.left) / r.width) * dur);
            }}>
              {sig && <svg viewBox={`0 0 ${sig.loudness.length} 60`} preserveAspectRatio="none" className="absolute inset-0 h-full w-full">
                <polyline fill="none" stroke="#6b6b76" strokeWidth="0.6" points={sig.loudness.map((v, i) => `${i},${60 - Math.max(0, Math.min(60, v + 60))}`).join(" ")} />
              </svg>}
              {(moments ?? []).map((m) => (
                <div key={m.id} title={m.title} className={`absolute top-0 h-full ${m.status === "selected" ? "bg-accent/30 ring-1 ring-accent/60" : "bg-sky-400/10"}`}
                  style={{ left: `${(m.start / dur) * 100}%`, width: `${((m.end - m.start) / dur) * 100}%` }} />
              ))}
              {sig?.events.filter((e) => e.type === "laughter_like").map((e, i) => (
                <div key={i} className="absolute bottom-0 h-2 w-0.5 bg-amber-300" style={{ left: `${(e.t / dur) * 100}%` }} />
              ))}
              {sig?.scene_cuts.map((c, i) => <div key={`c${i}`} className="absolute top-0 h-2 w-px bg-sky-300/70" style={{ left: `${(c / dur) * 100}%` }} />)}
              <div className="absolute top-0 h-full w-px bg-white" style={{ left: `${(t / dur) * 100}%` }} />
            </div>
            <div className="mt-2 flex flex-wrap gap-4 text-xs text-ink-500">
              <span><span className="mr-1 inline-block h-2 w-3 bg-accent/40" />selected moment</span>
              <span><span className="mr-1 inline-block h-2 w-3 bg-sky-400/20" />candidate</span>
              <span><span className="mr-1 inline-block h-2 w-0.5 bg-amber-300" />laughter-like audio</span>
              <span><span className="mr-1 inline-block h-2 w-px bg-sky-300" />scene cut</span>
            </div>
            {s.analysis?.summary && <p className="mt-4 whitespace-pre-line text-sm text-ink-300">{s.analysis.summary}</p>}
          </Card>
          <div className="space-y-4">
            <h2 className="text-sm font-medium text-ink-300">Moments in this video</h2>
            {!moments?.length ? <Empty title="No moments yet" /> : moments.map((m) => <MomentCard key={m.id} m={m} compact onChange={reloadM} />)}
          </div>
        </div>
        <Card className="xl:col-span-2" title={`Transcript${tr ? ` · ${tr.word_count} words` : ""}`}>
          {!tr ? <div className="text-sm text-ink-500">Not transcribed yet.</div> : (
            <div className="scroll-thin max-h-[80vh] space-y-1 overflow-y-auto pr-2 text-sm">
              {tr.segments.map((seg) => (
                <button key={seg.id} onClick={() => seek(seg.s)}
                  className={`block w-full rounded-lg px-2 py-1 text-left hover:bg-ink-800 ${t >= seg.s && t < seg.e ? "bg-ink-800 text-ink-100" : "text-ink-300"}`}>
                  <span className="mr-2 text-xs tabular-nums text-ink-500">{fmtTime(seg.s)}</span>{seg.text}
                </button>
              ))}
            </div>
          )}
        </Card>
      </div>
    </>
  );
}
