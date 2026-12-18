"use client";

import Link from "next/link";
import { useParams } from "next/navigation";
import { useEffect, useRef, useState } from "react";
import { api, fmtDate, fmtTime, mediaUrl, useApi } from "@/lib/api";
import type { Account, Caption, Check, Clip } from "@/lib/types";
import { SCORE_LABELS } from "@/components/MomentCard";
import {
  Badge, Button, Card, Empty, ErrorBox, Field, inputCls, Notice, PageHeader, PLATFORM_LABEL, ScoreBar, Tabs,
} from "@/components/ui";

function Checks({ checks }: { checks: Check[] }) {
  return (
    <ul className="space-y-1.5">
      {checks.map((c, i) => (
        <li key={i} className="flex items-start gap-2 text-sm">
          <span className={c.passed ? "text-emerald-400" : c.severity === "warning" ? "text-amber-400" : "text-rose-400"}>
            {c.passed ? "✓" : c.severity === "warning" ? "!" : "✕"}
          </span>
          <span>
            <span className="text-ink-200">{c.name.replace(/_/g, " ")}</span>
            {c.detail && <span className="text-ink-500"> · {c.detail}</span>}
          </span>
        </li>
      ))}
    </ul>
  );
}

function SourcePlayer({ clip }: { clip: Clip }) {
  const ref = useRef<HTMLVideoElement>(null);
  const key = clip.source?.storage_key;
  useEffect(() => {
    const v = ref.current;
    if (!v) return;
    const seek = () => { v.currentTime = clip.start; };
    const stop = () => { if (v.currentTime > clip.end) v.pause(); };
    v.addEventListener("loadedmetadata", seek);
    v.addEventListener("timeupdate", stop);
    return () => { v.removeEventListener("loadedmetadata", seek); v.removeEventListener("timeupdate", stop); };
  }, [clip.start, clip.end]);
  if (!key) return <Empty title="Source file not available" />;
  return (
    <div>
      <video ref={ref} src={mediaUrl(key)} controls preload="metadata" className="w-full rounded-xl bg-black" />
      <div className="mt-2 flex items-center justify-between text-xs text-ink-500">
        <span>Source {fmtTime(clip.start)} – {fmtTime(clip.end)}</span>
        <button className="text-accent hover:underline" onClick={() => { if (ref.current) { ref.current.currentTime = clip.start; ref.current.play(); } }}>
          Play moment
        </button>
      </div>
    </div>
  );
}

function CaptionEditor({ clipId, cap, onSaved }: { clipId: string; cap: Caption; onSaved: () => void }) {
  const [text, setText] = useState(cap.caption);
  const [title, setTitle] = useState(cap.title ?? "");
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const dirty = text !== cap.caption || title !== (cap.title ?? "");
  async function save() {
    setBusy(true); setErr(null);
    try {
      await api(`/api/clips/${clipId}/captions/${cap.platform}`, { method: "PUT", json: { caption: text, title: title || null } });
      onSaved();
    } catch (e) { setErr(e instanceof Error ? e.message : String(e)); } finally { setBusy(false); }
  }
  return (
    <div className="space-y-3 rounded-xl border border-ink-800 p-4">
      <div className="flex items-center justify-between">
        <div className="text-sm font-medium text-ink-200">{PLATFORM_LABEL[cap.platform] ?? cap.platform}</div>
        {cap.edited_by_user && <Badge tone="blue">edited</Badge>}
      </div>
      <ErrorBox error={err} />
      {cap.platform === "youtube" && (
        <Field label="Title"><input className={inputCls} value={title} maxLength={100} onChange={(e) => setTitle(e.target.value)} /></Field>
      )}
      <Field label="Caption" hint={`${text.length} characters. Saving re-runs the compliance check.`}>
        <textarea className={`${inputCls} min-h-28`} value={text} onChange={(e) => setText(e.target.value)} />
      </Field>
      <div className="flex justify-end">
        <Button variant="primary" disabled={!dirty || busy} onClick={save}>{busy ? "Saving…" : "Save caption"}</Button>
      </div>
    </div>
  );
}

function EditForm({ clip, onDone }: { clip: Clip; onDone: () => void }) {
  const plan = clip.edit_plan as Record<string, unknown>;
  const [start, setStart] = useState(clip.start.toFixed(2));
  const [end, setEnd] = useState(clip.end.toFixed(2));
  const [layout, setLayout] = useState(String(plan.layout ?? "track"));
  const [removeSilence, setRemoveSilence] = useState(plan.remove_silence !== false);
  const [uppercase, setUppercase] = useState(Boolean(plan.uppercase));
  const [position, setPosition] = useState(String(plan.subtitle_position ?? 0.68));
  const [corrections, setCorrections] = useState(
    Object.entries((plan.subtitle_corrections as Record<string, string>) ?? {}).map(([a, b]) => `${a} => ${b}`).join("\n"));
  const [emphasis, setEmphasis] = useState(((plan.emphasis as string[]) ?? []).join(", "));
  const [hookText, setHookText] = useState(String(plan.hook_text ?? ""));
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);

  async function submit() {
    setBusy(true); setErr(null);
    const subtitle_corrections: Record<string, string> = {};
    for (const line of corrections.split("\n")) {
      const [a, b] = line.split("=>").map((s) => s?.trim());
      if (a && b) subtitle_corrections[a] = b;
    }
    try {
      await api(`/api/clips/${clip.id}/edit`, {
        method: "POST",
        json: {
          start: Number(start), end: Number(end), layout, remove_silence: removeSilence, uppercase,
          subtitle_position: Number(position), subtitle_corrections,
          emphasis: emphasis.split(",").map((s) => s.trim()).filter(Boolean),
          hook_text: hookText.trim(),
        },
      });
      onDone();
    } catch (e) { setErr(e instanceof Error ? e.message : String(e)); } finally { setBusy(false); }
  }

  return (
    <div className="space-y-4">
      <Notice tone="blue">Saving re-renders the clip and runs QC and compliance again. Publishing stays blocked until both pass.</Notice>
      <ErrorBox error={err} />
      <div className="grid grid-cols-2 gap-4 md:grid-cols-4">
        <Field label="Start (s)"><input className={inputCls} type="number" step="0.1" value={start} onChange={(e) => setStart(e.target.value)} /></Field>
        <Field label="End (s)"><input className={inputCls} type="number" step="0.1" value={end} onChange={(e) => setEnd(e.target.value)} /></Field>
        <Field label="Layout">
          <select className={inputCls} value={layout} onChange={(e) => setLayout(e.target.value)}>
            <option value="track">Track speaker (crop)</option>
            <option value="fit">Fit with blurred background</option>
            <option value="native">Native vertical</option>
          </select>
        </Field>
        <Field label="Subtitle height" hint="0.5 = middle, 0.8 = low">
          <input className={inputCls} type="number" min={0.5} max={0.8} step={0.01} value={position} onChange={(e) => setPosition(e.target.value)} />
        </Field>
      </div>
      <div className="flex flex-wrap gap-6 text-sm text-ink-300">
        <label className="flex items-center gap-2"><input type="checkbox" checked={removeSilence} onChange={(e) => setRemoveSilence(e.target.checked)} /> Shorten long pauses</label>
        <label className="flex items-center gap-2"><input type="checkbox" checked={uppercase} onChange={(e) => setUppercase(e.target.checked)} /> Uppercase subtitles</label>
      </div>
      <Field label="Hook text" hint="Shown on screen for the first 3 seconds; leave empty for none">
        <input className={inputCls} maxLength={80} value={hookText} onChange={(e) => setHookText(e.target.value)} placeholder="Rust is géén herstel" />
      </Field>
      <Field label="Subtitle corrections" hint="One per line: wrong => right">
        <textarea className={`${inputCls} min-h-20 font-mono`} value={corrections} onChange={(e) => setCorrections(e.target.value)} placeholder="clip army => Clip Army" />
      </Field>
      <Field label="Emphasised words" hint="Comma separated; shown in the accent colour">
        <input className={inputCls} value={emphasis} onChange={(e) => setEmphasis(e.target.value)} />
      </Field>
      <div className="flex justify-end"><Button variant="primary" disabled={busy} onClick={submit}>{busy ? "Queuing…" : "Re-render with changes"}</Button></div>
    </div>
  );
}

function PublishPanel({ clip, onDone }: { clip: Clip; onDone: () => void }) {
  const { data: accounts } = useApi<Account[]>("/api/accounts");
  const [platform, setPlatform] = useState("tiktok");
  const [mode, setMode] = useState("package");
  const [account, setAccount] = useState("");
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const [msg, setMsg] = useState<string | null>(null);
  const accs = (accounts ?? []).filter((a) => a.platform === platform);
  const comp = clip.compliance?.find((c) => c.platform === platform);
  const ready = clip.status === "ready";

  async function go() {
    if (mode !== "package") {
      const ok = window.confirm(`Upload this clip to ${PLATFORM_LABEL[platform]} (${mode})? The upload runs only if QC and compliance still pass at that moment.`);
      if (!ok) return;
    }
    setBusy(true); setErr(null); setMsg(null);
    try {
      await api(`/api/clips/${clip.id}/publish`, { method: "POST", json: { platform, mode, account_id: account || null } });
      setMsg(mode === "package" ? "Package is being built. It appears under Publications when ready." : "Upload queued. Status updates only after the platform confirms it.");
      onDone();
    } catch (e) { setErr(e instanceof Error ? e.message : String(e)); } finally { setBusy(false); }
  }

  return (
    <div className="space-y-4">
      {!ready && <Notice>This clip is “{clip.status.replace(/_/g, " ")}”. Only clips that passed QC can be published or packaged.</Notice>}
      <ErrorBox error={err} />
      {msg && <Notice tone="green">{msg}</Notice>}
      <div className="grid gap-4 md:grid-cols-3">
        <Field label="Platform">
          <select className={inputCls} value={platform} onChange={(e) => { setPlatform(e.target.value); setAccount(""); }}>
            {Object.entries(PLATFORM_LABEL).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
          </select>
        </Field>
        <Field label="Mode" hint={{
          package: "A zip with the video, caption and checklist, for manual upload.",
          private: "Uploaded as private / only-me, so you can review it on the platform first.",
          draft: "Sent to the TikTok inbox as a draft (TikTok only).",
          direct: "Posted publicly. Needs an audited app on TikTok and a verified project on YouTube.",
        }[mode]}>
          <select className={inputCls} value={mode} onChange={(e) => setMode(e.target.value)}>
            <option value="package">Download package</option>
            <option value="private">Private upload</option>
            {platform === "tiktok" && <option value="draft">Draft (inbox)</option>}
            <option value="direct">Publish publicly</option>
          </select>
        </Field>
        {mode !== "package" && (
          <Field label="Account">
            <select className={inputCls} value={account} onChange={(e) => setAccount(e.target.value)}>
              <option value="">Choose…</option>
              {accs.map((a) => <option key={a.id} value={a.id}>{a.display_name}</option>)}
            </select>
          </Field>
        )}
      </div>
      {mode !== "package" && !accs.length && (
        <Notice>No {PLATFORM_LABEL[platform]} account connected. <Link className="text-accent underline" href="/publishing">Connect one</Link>.</Notice>
      )}
      {comp && !comp.passed && <Notice>Compliance for {PLATFORM_LABEL[platform]} has not passed. The publish job will refuse to upload.</Notice>}
      <div className="flex justify-end">
        <Button variant="primary" disabled={!ready || busy || (mode !== "package" && !account)} onClick={go}>
          {busy ? "Queuing…" : mode === "package" ? "Build package" : "Upload"}
        </Button>
      </div>
      {!!clip.publications?.length && (
        <div className="space-y-2 pt-2">
          <div className="text-xs uppercase tracking-wider text-ink-500">Publications</div>
          {clip.publications.map((p) => (
            <div key={p.id} className="flex flex-wrap items-center gap-3 rounded-xl border border-ink-800 px-3 py-2 text-sm">
              <span className="text-ink-200">{PLATFORM_LABEL[p.platform]}</span>
              <Badge>{p.status}</Badge>
              <span className="text-ink-500">{p.mode}</span>
              {p.url && <a className="text-accent underline" href={p.url} target="_blank" rel="noreferrer">View post</a>}
              {p.package_key && <a className="text-accent underline" href={mediaUrl(p.package_key)}>Download zip</a>}
              {p.error && <span className="text-rose-300">{p.error}</span>}
            </div>
          ))}
        </div>
      )}
    </div>
  );
}

export default function ClipDetail() {
  const { id } = useParams<{ id: string }>();
  const { data: clip, error, reload } = useApi<Clip>(`/api/clips/${id}`, { poll: 6000 });
  const [tab, setTab] = useState("review");
  if (error) return <ErrorBox error={error} />;
  if (!clip) return <div className="text-sm text-ink-500">Loading…</div>;
  const render = clip.renders?.find((r) => r.status === "done");
  const m = clip.moment;
  const qc = clip.qc?.[0];

  return (
    <>
      <PageHeader
        title={m?.title ?? "Clip"}
        subtitle={<>
          <Link className="hover:text-ink-200" href={`/campaigns/${clip.campaign_id}`}>Campaign</Link> · source{" "}
          <Link className="hover:text-ink-200" href={`/videos/${clip.source_video_id}`}>{clip.source?.title}</Link> · attempt {clip.attempts} of 3 · updated {fmtDate(clip.updated_at)}
        </>}
        actions={<>
          <Badge>{clip.status}</Badge>
          {clip.compliance_status !== "pending" && <Badge>{`compliance ${clip.compliance_status}`}</Badge>}
          <Button onClick={async () => { await api(`/api/clips/${clip.id}/compliance`, { method: "POST" }); reload(); }}>Re-check compliance</Button>
        </>}
      />
      {clip.failure_reason && <div className="mb-6"><Notice>{clip.failure_reason}</Notice></div>}

      <div className="grid gap-6 lg:grid-cols-[minmax(0,360px)_1fr]">
        <div className="space-y-4">
          <div className="overflow-hidden rounded-2xl border border-ink-800 bg-black">
            {render?.storage_key ? (
              <video key={render.id} src={mediaUrl(render.storage_key)} poster={mediaUrl(render.thumbnail_key)} controls className="aspect-[9/16] w-full" />
            ) : <div className="grid aspect-[9/16] place-items-center text-sm text-ink-500">{clip.status === "failed" ? "No passing render" : "Rendering…"}</div>}
          </div>
          {render && (
            <div className="flex flex-wrap gap-2 text-xs text-ink-500">
              <span>{fmtTime(render.duration)}</span>·<span>v{render.attempt}</span>
              {render.storage_key && <a className="text-accent hover:underline" href={mediaUrl(render.storage_key)} download>Download MP4</a>}
            </div>
          )}
        </div>

        <div>
          <Tabs value={tab} onChange={setTab} tabs={[
            { id: "review", label: "AI review" }, { id: "qc", label: "Quality control" }, { id: "compliance", label: "Compliance" },
            { id: "captions", label: "Captions" }, { id: "edit", label: "Edit" }, { id: "publish", label: "Publish" },
          ]} />

          {tab === "review" && m && (
            <div className="space-y-4">
              <Card title="Why this moment">
                <p className="text-sm text-ink-200">{m.reason}</p>
                {m.hook && <p className="mt-3 text-sm"><span className="text-ink-500">Hook: </span><span className="text-ink-100">{m.hook}</span></p>}
                {m.context_notes && <p className="mt-2 text-sm text-ink-400">{m.context_notes}</p>}
                <div className="mt-4 grid grid-cols-1 gap-x-6 gap-y-2 sm:grid-cols-2">
                  {Object.entries(SCORE_LABELS).map(([k, label]) => (
                    <div key={k}>
                      <div className="flex justify-between text-xs text-ink-400"><span>{label}</span><span className="tabular-nums">{(m.scores[k] ?? 0).toFixed(1)}</span></div>
                      <ScoreBar value={m.scores[k] ?? 0} />
                    </div>
                  ))}
                </div>
                <div className="mt-4 text-sm text-ink-300">Overall <span className="font-semibold text-accent">{m.overall.toFixed(2)}</span>{m.category && <> · {m.category}</>}</div>
              </Card>
              <Card title="Source at these timestamps"><SourcePlayer clip={clip} /></Card>
              <Card title="Transcript"><p className="whitespace-pre-wrap text-sm text-ink-300">{m.transcript}</p></Card>
            </div>
          )}

          {tab === "qc" && (
            <div className="space-y-4">
              {!clip.qc?.length && <Empty title="No QC report yet" />}
              {clip.qc?.map((r, i) => (
                <Card key={r.id} title={<>Attempt {r.attempt} {i === 0 && "(latest)"}</>} actions={<Badge>{r.passed ? "passed" : "failed"}</Badge>}>
                  {r.summary && <p className="mb-3 text-sm text-ink-300">{r.summary}</p>}
                  <Checks checks={r.checks} />
                  {r.fixes && Object.keys(r.fixes).length > 0 && (
                    <pre className="mt-3 overflow-x-auto rounded-lg bg-ink-950 p-3 text-xs text-ink-400">{JSON.stringify(r.fixes, null, 2)}</pre>
                  )}
                </Card>
              ))}
              {qc && !qc.passed && clip.status === "failed" && <Notice>Three automatic attempts did not pass QC. Use the Edit tab to correct it manually.</Notice>}
            </div>
          )}

          {tab === "compliance" && (
            <div className="space-y-4">
              {!clip.compliance?.length && <Empty title="No compliance report yet">Compliance runs after QC passes and captions are written.</Empty>}
              {clip.compliance?.map((r) => (
                <Card key={r.id} title={<>{PLATFORM_LABEL[r.platform]} · rulebook v{r.rulebook_version}</>} actions={<Badge>{r.passed ? "passed" : "failed"}</Badge>}>
                  <Checks checks={r.checks} />
                </Card>
              ))}
            </div>
          )}

          {tab === "captions" && (
            <div className="space-y-4">
              {!clip.captions?.length && <Empty title="No captions yet" />}
              {clip.captions?.map((c) => <CaptionEditor key={`${c.id}-${c.caption.length}`} clipId={clip.id} cap={c} onSaved={reload} />)}
            </div>
          )}

          {tab === "edit" && <EditForm key={clip.updated_at} clip={clip} onDone={reload} />}
          {tab === "publish" && <PublishPanel clip={clip} onDone={reload} />}
        </div>
      </div>
    </>
  );
}
