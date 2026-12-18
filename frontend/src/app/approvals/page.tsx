"use client";

import Link from "next/link";
import { useState } from "react";
import { api, fmtDate, mediaUrl, useApi } from "@/lib/api";
import type { Clip, Publication } from "@/lib/types";
import { Badge, Button, Card, Empty, ErrorBox, Notice, PageHeader, PLATFORM_LABEL } from "@/components/ui";

type ApprovalCard = Clip & {
  title: string | null; overall: number | null; hook: string | null; render_key: string | null; thumbnail_key: string | null;
  publications: Publication[]; captions: Record<string, { title: string | null; caption: string }>;
};
type Submissions = { live: Publication[]; needs_link: Publication[]; cliparmy_url: string };
type Status = { telegram: boolean; supply: Record<string, { planned: number; wanted: number; short: number }> };

function left(iso?: string | null): string {
  if (!iso) return "";
  const m = Math.round((new Date(iso).getTime() - Date.now()) / 60000);
  if (m <= 0) return "verlopen";
  return m >= 60 ? `nog ${Math.floor(m / 60)} u ${m % 60} min` : `nog ${m} min`;
}

function ApprovalItem({ c, onDone }: { c: ApprovalCard; onDone: () => void }) {
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const first = c.publications[0]?.platform;
  const cap = first ? c.captions[first] : undefined;
  async function act(kind: "approve" | "reject") {
    setBusy(true); setErr(null);
    try { await api(`/api/clips/${c.id}/${kind}`, { method: "POST" }); onDone(); }
    catch (e) { setErr(e instanceof Error ? e.message : String(e)); }
    finally { setBusy(false); }
  }
  return (
    <Card>
      <div className="grid gap-4 md:grid-cols-[220px_1fr]">
        {c.render_key
          ? <video className="aspect-[9/16] w-full rounded-xl bg-black" src={mediaUrl(c.render_key)} poster={mediaUrl(c.thumbnail_key)} controls preload="none" />
          : <div className="aspect-[9/16] rounded-xl bg-ink-800" />}
        <div className="space-y-3 text-sm">
          <div className="flex items-start justify-between gap-2">
            <Link href={`/clips/${c.id}`} className="text-base font-semibold text-ink-100 hover:text-accent">{c.title ?? c.id.slice(0, 8)}</Link>
            {c.overall != null && <Badge>{`score ${c.overall.toFixed(1)}`}</Badge>}
          </div>
          <div className="text-ink-400">{(c.end - c.start).toFixed(0)} s{c.hook ? ` · “${c.hook}”` : ""}</div>
          <div className="space-y-1">
            {c.publications.filter((p) => ["awaiting_approval", "expired"].includes(p.status)).map((p) => (
              <div key={p.id} className="flex items-center gap-2">
                <span className="w-32 text-ink-300">{PLATFORM_LABEL[p.platform]}</span>
                <span className="text-ink-100">{p.status === "expired" ? "tijdstip verlopen, krijgt nieuw tijdstip" : fmtDate(p.scheduled_for)}</span>
                <Badge>{p.mode}</Badge>
              </div>
            ))}
          </div>
          {cap && <p className="whitespace-pre-wrap rounded-xl bg-ink-850 p-3 text-xs text-ink-300">{cap.caption}</p>}
          <ErrorBox error={err} />
          <div className="flex gap-2">
            <Button variant="primary" disabled={busy} onClick={() => act("approve")}>Goedkeuren</Button>
            <Button variant="danger" disabled={busy} onClick={() => act("reject")}>Afwijzen</Button>
          </div>
        </div>
      </div>
    </Card>
  );
}

function LinkForm({ p, onDone }: { p: Publication; onDone: () => void }) {
  const [url, setUrl] = useState("");
  const [err, setErr] = useState<string | null>(null);
  async function save() {
    setErr(null);
    try { await api(`/api/growth/publications/${p.id}/posted`, { method: "POST", json: { url } }); onDone(); }
    catch (e) { setErr(e instanceof Error ? e.message : String(e)); }
  }
  return (
    <div className="flex flex-wrap items-center gap-2 rounded-xl border border-ink-800 px-3 py-2 text-sm">
      <span className="w-32 text-ink-300">{PLATFORM_LABEL[p.platform]}</span>
      <span className="flex-1 text-ink-100">{p.clip_title ?? p.clip_id.slice(0, 8)}</span>
      <input className="w-72 rounded-lg bg-ink-850 px-2 py-1 text-ink-100 ring-1 ring-ink-700" placeholder="https://… link van je post"
        value={url} onChange={(e) => setUrl(e.target.value)} />
      <Button disabled={!url.startsWith("https://")} onClick={save}>Opslaan</Button>
      <ErrorBox error={err} />
    </div>
  );
}

export default function ApprovalsPage() {
  const { data: cards, error, reload } = useApi<ApprovalCard[]>("/api/autopilot/approvals", { poll: 15000 });
  const { data: subs, reload: reloadSubs } = useApi<Submissions>("/api/autopilot/submissions", { poll: 15000 });
  const { data: st } = useApi<Status>("/api/autopilot/status", { poll: 60000 });
  async function submitted(id: string) {
    await api(`/api/publications/${id}/submitted`, { method: "POST" });
    reloadSubs();
  }
  const open = (subs?.live ?? []).filter((p) => !p.submitted_at);
  const done = (subs?.live ?? []).filter((p) => p.submitted_at).slice(0, 10);
  const short = Object.entries(st?.supply ?? {}).filter(([, v]) => v.short > 0);
  return (
    <>
      <PageHeader title="Goedkeuren en indienen"
        subtitle="Elke clip wacht hier op jouw ja. Pas daarna wordt hij op het geplande tijdstip geplaatst. Live posts moeten binnen 3 uur bij Clip Army worden ingediend." />
      {st && !st.telegram && <div className="mb-4"><Notice>Telefoonmeldingen staan uit. Koppel de Telegram-bot (docs/automation/KOPPELEN.md) om vanaf je telefoon goed te keuren.</Notice></div>}
      {short.length > 0 && <div className="mb-4"><Notice>Te weinig clips gepland voor de komende 2 dagen: {short.map(([p, v]) => `${PLATFORM_LABEL[p]} ${v.planned}/${v.wanted}`).join(", ")}. Voeg een campagne of bronvideo toe.</Notice></div>}

      <Card title="Indienen bij Clip Army" className="mb-6"
        actions={subs && <a className="text-sm text-accent underline" href={subs.cliparmy_url} target="_blank" rel="noreferrer">Open Clip Army</a>}>
        {!open.length && !subs?.needs_link.length ? <p className="text-sm text-ink-500">Niets in te dienen.</p> : (
          <div className="space-y-2">
            {open.map((p) => (
              <div key={p.id} className="flex flex-wrap items-center gap-2 rounded-xl border border-ink-800 px-3 py-2 text-sm">
                <span className="w-32 text-ink-300">{PLATFORM_LABEL[p.platform]}</span>
                <span className="flex-1 text-ink-100">{p.clip_title ?? p.clip_id.slice(0, 8)}</span>
                {p.url && <a className="text-accent underline" href={p.url} target="_blank" rel="noreferrer">Post</a>}
                {p.url && <Button variant="ghost" onClick={() => navigator.clipboard.writeText(p.url!)}>Kopieer link</Button>}
                <Badge tone={left(p.submission_deadline) === "verlopen" ? "red" : "amber"}>{left(p.submission_deadline)}</Badge>
                <Button variant="primary" onClick={() => submitted(p.id)}>Ingediend</Button>
              </div>
            ))}
            {subs?.needs_link.map((p) => <LinkForm key={p.id} p={p} onDone={reloadSubs} />)}
          </div>
        )}
        {done.length > 0 && <p className="mt-3 text-xs text-ink-500">Recent ingediend: {done.map((p) => PLATFORM_LABEL[p.platform]).join(", ")}</p>}
      </Card>

      <ErrorBox error={error} />
      {!cards?.length ? <Empty title="Geen clips om goed te keuren">Nieuwe clips verschijnen hier zodra ze klaar en gecontroleerd zijn.</Empty> : (
        <div className="space-y-4">{cards.map((c) => <ApprovalItem key={c.id} c={c} onDone={reload} />)}</div>
      )}
    </>
  );
}
