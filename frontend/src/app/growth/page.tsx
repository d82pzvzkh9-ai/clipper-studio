"use client";

import Link from "next/link";
import { useState } from "react";
import { api, fmtNum, useApi } from "@/lib/api";
import { Badge, Button, Card, Empty, ErrorBox, Field, inputCls, Notice, PageHeader, PLATFORM_LABEL, Stat, Table, Tabs, Td } from "@/components/ui";

type Slot = { at: string; local: string; window: string };
type Scheduled = { publication_id: string; clip_id: string; title: string; status: string; mode: string; at: string; local: string; window: string | null; explore: boolean };
type Plan = {
  timezone: string;
  platforms: Record<string, { scheduled: Scheduled[]; free_slots: Slot[] }>;
  recommended: Record<string, { configured: number; ready_clips: number; days_of_supply: number | null; note: string | null }>;
};
type Metrics = Record<string, number | undefined>;
type Row = {
  publication_id: string; clip_id: string; platform: string; title: string; url: string | null; published_at: string;
  age_hours: number; hook_type: string; window: string; weekday: string; duration: number; explore: boolean; manual: boolean;
  primary_age: string; primary: Metrics | null; latest: Metrics; retention: number | null; share_rate: number | null;
  growth_score: number | null;
};
type PlatformCmp = { platform: string; posts: number; measured: number; primary_age: string; median_views: number | null;
  median_retention: number | null; median_share_rate: number | null; median_viewed_rate: number | null };
type Arm = { arm: string; n: number; posterior_mean: number; ci90: [number, number]; p_best: number; confidence: string; clips_needed: number };
type Experiment = { platform: string; feature: string; label: string; min_n: number; arms: Arm[] };
type Report = {
  generated_at: string; posts: number; scored: number; recommendations: string[];
  weak_spots: { publication_id: string; platform: string; title: string; problem: string; detail: string; hook_type: string }[];
  experiments: Experiment[]; narrative: { summary: string; actions: string[] } | null;
};
type Decision = { id: string; kind: string; platform: string | null; status: string; summary: string; created_at: string };
type Config = {
  timezone: string; scheduler_enabled: boolean; availability: { start: string; end: string }; submission_window_h: number;
  exploration_rate: number; auto_apply_schedule: boolean;
  platforms: Record<string, { per_day: number; max_per_day: number; min_gap_h: number; schedule: Record<string, string[]> }>;
};

const PLATFORMS = ["tiktok", "instagram", "youtube"];
const DAYS = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"];
const pct = (v?: number | null) => (v == null ? "–" : `${Math.round(v * 100)}%`);

export default function GrowthPage() {
  const [tab, setTab] = useState("schedule");
  return (
    <>
      <PageHeader title="Growth Engine"
        subtitle="When to post, how clips perform, and what the data says to change. Times are in the audience's time zone." />
      <Tabs value={tab} onChange={setTab} tabs={[
        { id: "schedule", label: "Schedule" }, { id: "performance", label: "Performance" },
        { id: "insights", label: "Insights & experiments" }, { id: "settings", label: "Settings" }]} />
      {tab === "schedule" && <ScheduleTab />}
      {tab === "performance" && <PerformanceTab />}
      {tab === "insights" && <InsightsTab />}
      {tab === "settings" && <SettingsTab />}
    </>
  );
}

function ScheduleTab() {
  const { data, error, reload } = useApi<Plan>("/api/growth/schedule", { poll: 60000 });
  const [posting, setPosting] = useState<string | null>(null);
  const [url, setUrl] = useState("");
  const [err, setErr] = useState<string | null>(null);
  const markPosted = async (pid: string) => {
    setErr(null);
    try {
      await api(`/api/growth/publications/${pid}/posted`, { method: "POST", json: { url } });
      setPosting(null); setUrl(""); reload();
    } catch (e) { setErr(e instanceof Error ? e.message : String(e)); }
  };
  return (
    <>
      <ErrorBox error={error || err} />
      <div className="mb-4"><Notice tone="blue">Post manual packages at the planned time and submit the link to Clip Army within 3 hours. Then mark the post as posted here so it is measured.</Notice></div>
      <div className="grid gap-6 lg:grid-cols-3">
        {PLATFORMS.map((p) => {
          const pl = data?.platforms[p];
          const rec = data?.recommended[p];
          return (
            <Card key={p} title={PLATFORM_LABEL[p]} actions={rec && <span className="text-xs text-ink-400">{rec.configured}/day · {rec.ready_clips} ready</span>}>
              {rec?.note && <p className="mb-3 text-xs text-amber-200">{rec.note}</p>}
              <h3 className="mb-2 text-xs uppercase tracking-wider text-ink-500">Planned</h3>
              {pl?.scheduled.length ? (
                <ul className="mb-4 space-y-2">
                  {pl.scheduled.map((s) => (
                    <li key={s.publication_id} className="rounded-xl border border-ink-800 p-3 text-sm">
                      <div className="flex items-center justify-between gap-2">
                        <span className="font-medium text-ink-100">{s.local}</span>
                        <span className="flex gap-1">{s.explore && <Badge tone="blue">test slot</Badge>}<Badge>{s.status}</Badge></span>
                      </div>
                      <Link href={`/clips/${s.clip_id}`} className="mt-1 block truncate text-ink-300 hover:text-accent">{s.title}</Link>
                      {s.mode === "package" && s.status !== "published" && (posting === s.publication_id ? (
                        <div className="mt-2 flex gap-2">
                          <input className={inputCls} placeholder="https://… link to the post" value={url} onChange={(e) => setUrl(e.target.value)} />
                          <Button variant="primary" onClick={() => markPosted(s.publication_id)} disabled={!url}>Save</Button>
                        </div>
                      ) : <Button className="mt-2" onClick={() => setPosting(s.publication_id)}>Mark as posted</Button>)}
                    </li>
                  ))}
                </ul>
              ) : <p className="mb-4 text-sm text-ink-500">Nothing planned.</p>}
              <h3 className="mb-2 text-xs uppercase tracking-wider text-ink-500">Next free slots</h3>
              <ul className="space-y-1 text-sm text-ink-300">
                {(pl?.free_slots ?? []).slice(0, 7).map((s) => <li key={s.at} className="flex justify-between"><span>{s.local}</span><span className="text-ink-500">{s.window.replace("_", " ")}</span></li>)}
              </ul>
            </Card>
          );
        })}
      </div>
      {data && <p className="mt-4 text-xs text-ink-500">Time zone: {data.timezone}</p>}
    </>
  );
}

function MetricsForm({ row, onDone }: { row: Row; onDone: () => void }) {
  const [f, setF] = useState<Record<string, string>>({});
  const [err, setErr] = useState<string | null>(null);
  const fields: [string, string][] = [["views", "Views"], ["likes", "Likes"], ["comments", "Comments"], ["shares", "Shares"], ["saves", "Saves"],
    ["avg_watch_seconds", "Avg watch (s)"], ["completion_rate", "Completion (0-1)"], ["viewed_rate", "Viewed vs swiped (0-1)"], ["follows", "Follows"]];
  const save = async () => {
    const body: Record<string, number> = {};
    for (const [k, v] of Object.entries(f)) if (v !== "") body[k] = Number(v);
    try { await api(`/api/growth/publications/${row.publication_id}/metrics`, { method: "POST", json: body }); onDone(); }
    catch (e) { setErr(e instanceof Error ? e.message : String(e)); }
  };
  return (
    <div className="mt-3 rounded-xl border border-ink-800 p-3">
      <ErrorBox error={err} />
      <div className="grid grid-cols-3 gap-2">
        {fields.map(([k, l]) => <Field key={k} label={l}><input className={inputCls} inputMode="decimal" value={f[k] ?? ""} onChange={(e) => setF({ ...f, [k]: e.target.value })} /></Field>)}
      </div>
      <Button className="mt-3" variant="primary" onClick={save}>Save metrics</Button>
    </div>
  );
}

function PerformanceTab() {
  const [platform, setPlatform] = useState("");
  const { data, error, reload } = useApi<{ rows: Row[]; platforms: PlatformCmp[] }>(`/api/growth/analytics${platform ? `?platform=${platform}` : ""}`);
  const [open, setOpen] = useState<string | null>(null);
  return (
    <>
      <ErrorBox error={error} />
      <div className="mb-6 grid grid-cols-1 gap-4 lg:grid-cols-3">
        {(data?.platforms ?? []).map((p) => (
          <Stat key={p.platform} label={`${PLATFORM_LABEL[p.platform]} · median views at ${p.primary_age}`} value={fmtNum(p.median_views)}
            hint={`${p.measured}/${p.posts} measured · retention ${pct(p.median_retention)} · shares ${pct(p.median_share_rate)}`} />
        ))}
      </div>
      <Card title="Posts" actions={
        <select className={`${inputCls} w-48`} value={platform} onChange={(e) => setPlatform(e.target.value)}>
          <option value="">All platforms</option>
          {PLATFORMS.map((p) => <option key={p} value={p}>{PLATFORM_LABEL[p]}</option>)}
        </select>}>
        {data?.rows.length ? (
          <Table head={["Clip", "Platform", "Posted", "Hook", "Window", "Views", "Retention", "Score", ""]}>
            {data.rows.map((r) => (
              <tr key={r.publication_id}>
                <Td className="max-w-xs"><Link href={`/clips/${r.clip_id}`} className="block truncate text-ink-100 hover:text-accent">{r.title}</Link>
                  {open === r.publication_id && <MetricsForm row={r} onDone={() => { setOpen(null); reload(); }} />}</Td>
                <Td>{PLATFORM_LABEL[r.platform]}</Td>
                <Td className="text-ink-400">{new Date(r.published_at).toLocaleString("nl-NL", { weekday: "short", day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" })}</Td>
                <Td><Badge tone="gray">{r.hook_type}</Badge></Td>
                <Td className="text-ink-400">{r.window.replace("_", " ")}{r.explore ? " · test" : ""}</Td>
                <Td className="tabular-nums">{fmtNum(r.latest.views)}</Td>
                <Td className="tabular-nums">{pct(r.retention)}</Td>
                <Td className="tabular-nums">{r.growth_score == null ? <span className="text-ink-500">pending</span> : r.growth_score.toFixed(2)}</Td>
                <Td><Button variant="ghost" onClick={() => setOpen(open === r.publication_id ? null : r.publication_id)}>Add metrics</Button></Td>
              </tr>
            ))}
          </Table>
        ) : <Empty title="No published posts yet">Posts appear here once they are published or marked as posted.</Empty>}
      </Card>
      <p className="mt-3 text-xs text-ink-500">Score compares a post with others on the same platform and campaign (log views, retention, share rate) at a fixed age: 72 h for TikTok and Reels, 7 days for Shorts.</p>
    </>
  );
}

const CONF_TONE: Record<string, string> = { confident: "green", inconclusive: "amber", "early signal": "blue", "not enough data": "gray" };

function InsightsTab() {
  const { data, error, reload } = useApi<{ report: Report | null; priors: { prompt: string | null; hook_bonus: Record<string, number> } }>("/api/growth/insights");
  const { data: decisions, reload: reloadD } = useApi<Decision[]>("/api/growth/decisions");
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const run = async () => {
    setBusy(true); setErr(null);
    try { await api("/api/growth/analyze?use_ai=true", { method: "POST" }); reload(); reloadD(); }
    catch (e) { setErr(e instanceof Error ? e.message : String(e)); } finally { setBusy(false); }
  };
  const act = async (id: string, what: "apply" | "reject") => {
    try { await api(`/api/growth/decisions/${id}/${what}`, { method: "POST" }); reloadD(); }
    catch (e) { setErr(e instanceof Error ? e.message : String(e)); }
  };
  const rep = data?.report;
  return (
    <>
      <ErrorBox error={error || err} />
      <div className="mb-4 flex items-center justify-between">
        <p className="text-sm text-ink-400">{rep ? `Last analysis ${new Date(rep.generated_at).toLocaleString("nl-NL")} · ${rep.scored} of ${rep.posts} posts measurable` : "No analysis yet."}</p>
        <Button variant="primary" onClick={run} disabled={busy}>{busy ? "Analysing…" : "Analyse now"}</Button>
      </div>
      <div className="grid gap-6 lg:grid-cols-2">
        <Card title="Recommendations">
          {rep?.narrative && <p className="mb-3 text-sm text-ink-200">{rep.narrative.summary}</p>}
          {rep?.recommendations.length ? <ul className="list-disc space-y-2 pl-5 text-sm text-ink-300">{rep.recommendations.map((r, i) => <li key={i}>{r}</li>)}</ul>
            : <Empty title="No recommendations yet" />}
          {data?.priors.prompt && <p className="mt-4 text-xs text-ink-500">Fed to the moment finder: {data.priors.prompt}</p>}
        </Card>
        <Card title="Proposed strategy changes">
          {decisions?.length ? (
            <ul className="space-y-3">
              {decisions.map((d) => (
                <li key={d.id} className="rounded-xl border border-ink-800 p-3 text-sm">
                  <div className="flex justify-between gap-2"><span className="text-ink-200">{d.summary}</span><Badge>{d.status}</Badge></div>
                  {d.status === "proposed" && <div className="mt-2 flex gap-2"><Button variant="primary" onClick={() => act(d.id, "apply")}>Apply</Button><Button onClick={() => act(d.id, "reject")}>Reject</Button></div>}
                </li>
              ))}
            </ul>
          ) : <Empty title="No proposals">Changes are proposed only when an option wins with at least 90% probability on enough clips.</Empty>}
        </Card>
        <Card title="Weak hooks and retention" className="lg:col-span-2">
          {rep?.weak_spots.length ? (
            <Table head={["Clip", "Platform", "Hook", "Problem"]}>
              {rep.weak_spots.map((w) => <tr key={w.publication_id + w.problem}><Td>{w.title}</Td><Td>{PLATFORM_LABEL[w.platform]}</Td><Td>{w.hook_type}</Td><Td className="text-ink-300">{w.detail}</Td></tr>)}
            </Table>
          ) : <Empty title="Nothing flagged" />}
        </Card>
        {(rep?.experiments ?? []).map((e) => (
          <Card key={e.platform + e.feature} title={`${PLATFORM_LABEL[e.platform]} · ${e.label}`}>
            <Table head={["Option", "Clips", "Score (90% range)", "P(best)", ""]}>
              {e.arms.map((a) => (
                <tr key={a.arm}>
                  <Td>{a.arm.replace(/_/g, " ")}</Td><Td className="tabular-nums">{a.n}</Td>
                  <Td className="tabular-nums">{a.posterior_mean.toFixed(2)} ({a.ci90[0].toFixed(2)} – {a.ci90[1].toFixed(2)})</Td>
                  <Td className="tabular-nums">{pct(a.p_best)}</Td>
                  <Td><Badge tone={CONF_TONE[a.confidence]}>{a.confidence}</Badge></Td>
                </tr>
              ))}
            </Table>
          </Card>
        ))}
      </div>
    </>
  );
}

function SettingsTab() {
  const { data, error, reload } = useApi<{ config: Config }>("/api/growth/config");
  const [draft, setDraft] = useState<Config | null>(null);
  const [msg, setMsg] = useState<string | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const cfg = draft ?? data?.config;
  if (!cfg) return <ErrorBox error={error} />;
  const set = (c: Config) => setDraft(structuredClone(c));
  const save = async () => {
    setErr(null); setMsg(null);
    try { await api("/api/growth/config", { method: "PUT", json: cfg }); setDraft(null); reload(); setMsg("Saved."); }
    catch (e) { setErr(e instanceof Error ? e.message : String(e)); }
  };
  return (
    <>
      <ErrorBox error={err} />
      {msg && <div className="mb-4"><Notice tone="green">{msg}</Notice></div>}
      <Card title="General" className="mb-6">
        <div className="grid gap-4 md:grid-cols-3">
          <Field label="Audience time zone"><input className={inputCls} value={cfg.timezone} onChange={(e) => set({ ...cfg, timezone: e.target.value })} /></Field>
          <Field label="Available from"><input className={inputCls} value={cfg.availability.start} onChange={(e) => set({ ...cfg, availability: { ...cfg.availability, start: e.target.value } })} /></Field>
          <Field label="Available until"><input className={inputCls} value={cfg.availability.end} onChange={(e) => set({ ...cfg, availability: { ...cfg.availability, end: e.target.value } })} /></Field>
          <Field label="Clip Army submission window (hours)" hint="Nothing is planned later than 'available until' minus this.">
            <input className={inputCls} type="number" value={cfg.submission_window_h} onChange={(e) => set({ ...cfg, submission_window_h: Number(e.target.value) })} /></Field>
          <Field label="Share of test slots (0–0.5)"><input className={inputCls} type="number" step="0.05" value={cfg.exploration_rate} onChange={(e) => set({ ...cfg, exploration_rate: Number(e.target.value) })} /></Field>
          <Field label="Options">
            <label className="flex items-center gap-2 text-sm text-ink-300"><input type="checkbox" checked={cfg.scheduler_enabled} onChange={(e) => set({ ...cfg, scheduler_enabled: e.target.checked })} /> Schedule auto-publishing</label>
            <label className="mt-1 flex items-center gap-2 text-sm text-ink-300"><input type="checkbox" checked={cfg.auto_apply_schedule} onChange={(e) => set({ ...cfg, auto_apply_schedule: e.target.checked })} /> Apply proven schedule changes automatically</label>
          </Field>
        </div>
      </Card>
      <div className="grid gap-6 lg:grid-cols-3">
        {PLATFORMS.map((p) => {
          const pc = cfg.platforms[p];
          const upd = (patch: Partial<typeof pc>) => set({ ...cfg, platforms: { ...cfg.platforms, [p]: { ...pc, ...patch } } });
          return (
            <Card key={p} title={PLATFORM_LABEL[p]}>
              <div className="mb-4 grid grid-cols-3 gap-2">
                <Field label="Per day"><input className={inputCls} type="number" value={pc.per_day} onChange={(e) => upd({ per_day: Number(e.target.value) })} /></Field>
                <Field label="Max/day"><input className={inputCls} type="number" value={pc.max_per_day} onChange={(e) => upd({ max_per_day: Number(e.target.value) })} /></Field>
                <Field label="Gap (h)"><input className={inputCls} type="number" value={pc.min_gap_h} onChange={(e) => upd({ min_gap_h: Number(e.target.value) })} /></Field>
              </div>
              {DAYS.map((d) => (
                <Field key={d} label={d}>
                  <input className={`${inputCls} mb-2`} value={(pc.schedule[d] ?? []).join(", ")}
                    onChange={(e) => upd({ schedule: { ...pc.schedule, [d]: e.target.value.split(",").map((s) => s.trim()).filter(Boolean) } })} />
                </Field>
              ))}
            </Card>
          );
        })}
      </div>
      <div className="mt-6"><Button variant="primary" onClick={save} disabled={!draft}>Save settings</Button></div>
    </>
  );
}
