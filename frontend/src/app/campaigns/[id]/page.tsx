"use client";

import { useParams, useSearchParams } from "next/navigation";
import { Suspense, useState } from "react";
import { api, fmtDate, useApi } from "@/lib/api";
import type { Account, Campaign, Clip, Job, Moment } from "@/lib/types";
import ClipGrid from "@/components/ClipGrid";
import MomentCard from "@/components/MomentCard";
import RulebookPanel from "@/components/RulebookPanel";
import SourcesPanel from "@/components/SourcesPanel";
import { Badge, Button, Card, Empty, ErrorBox, Field, inputCls, Notice, PageHeader, PLATFORM_LABEL, Progress, Stat, Table, Tabs, Td } from "@/components/ui";

function CampaignDetailInner() {
  const { id } = useParams<{ id: string }>();
  const params = useSearchParams();
  const [tab, setTab] = useState(params.get("tab") ?? "overview");
  const { data: c, error, reload } = useApi<Campaign>(`/api/campaigns/${id}`, { poll: 6000 });
  const [err, setErr] = useState<string | null>(null);


  async function act(path: string, json?: unknown) {
    setErr(null);
    try { await api(`/api/campaigns/${id}/${path}`, { method: "POST", json }); reload(); }
    catch (e) { setErr(e instanceof Error ? e.message : String(e)); }
  }

  if (!c) return <ErrorBox error={error} />;
  const blocking = c.rulebook?.issues.filter((i) => i.severity === "blocking") ?? [];
  const pubBlocking = c.rulebook?.issues.filter((i) => i.severity === "publish_blocking") ?? [];

  return (
    <>
      <PageHeader title={c.name}
        subtitle={<span className="flex flex-wrap items-center gap-2"><Badge>{c.status}</Badge>{c.brand && <span>{c.brand}</span>}
          {c.clip_army_campaign_id && <span className="text-ink-500">· ID {c.clip_army_campaign_id}</span>}</span>}
        actions={<>
          {(c.status === "ready" || c.status === "draft" || c.status === "blocked") &&
            <Button variant="primary" disabled={!c.rulebook || c.rulebook.status === "blocked"} onClick={() => act("start")}>Start automation</Button>}
          {c.status === "running" && <Button onClick={() => act("pause")}>Pause</Button>}
          {c.status === "running" && <Button variant="ghost" onClick={() => act("start")}>Process new videos</Button>}
          {c.status === "paused" && <Button variant="primary" onClick={() => act("resume")}>Resume</Button>}
          {c.status !== "ended" && <Button variant="ghost" onClick={() => confirm("End this campaign? Processing and publishing stop.") && act("end")}>End</Button>}
        </>} />
      <ErrorBox error={err} />
      {c.status_reason && c.status !== "running" && <div className="mb-4"><Notice>{c.status_reason}</Notice></div>}
      {!c.joined_at && (
        <div className="mb-4"><Notice tone="blue">
          Only clips posted <b>after you joined</b> the campaign on cliparmy.nl count. <button className="ml-2 underline" onClick={() => act("joined", {})}>I have joined this campaign</button>
        </Notice></div>
      )}
      <Tabs value={tab} onChange={setTab} tabs={[
        { id: "overview", label: "Overview" },
        { id: "rules", label: <>Rulebook {blocking.length > 0 && <span className="ml-1 text-amber-300">●</span>}</> },
        { id: "sources", label: `Source videos (${c.stats?.sources ?? 0})` },
        { id: "moments", label: `Moments (${c.stats?.moments ?? 0})` },
        { id: "clips", label: `Clips (${c.stats?.clips ?? 0})` },
        { id: "settings", label: "Automation settings" },
        { id: "activity", label: "Activity" },
      ]} />
      {tab === "overview" && (
        <div className="space-y-6">
          <div className="grid grid-cols-2 gap-4 md:grid-cols-4">
            <Stat label="Videos analyzed" value={`${c.stats?.sources_analyzed}/${c.stats?.sources}`} />
            <Stat label="Moments" value={c.stats?.moments ?? 0} />
            <Stat label="Clips ready" value={c.stats?.clips_ready ?? 0} hint={c.stats?.clips_failed ? `${c.stats.clips_failed} failed QC` : undefined} />
            <Stat label="AI cost" value={`$${c.stats?.cost_usd.toFixed(2)}`} hint={`budget $${c.budget_usd}`} />
          </div>
          <Card title="Readiness">
            <ul className="space-y-2 text-sm">
              <Check ok={!!c.rulebook} label="Campaign briefing added and rulebook extracted" />
              <Check ok={!!c.rulebook && blocking.length === 0} label={blocking.length ? `Rulebook blocking issues: ${blocking.map((b) => b.message).join("; ")}` : "No blocking rule issues"} />
              <Check ok={(c.stats?.sources ?? 0) > 0} label="Source videos added" />
              <Check ok={!!c.joined_at} label={c.joined_at ? `Joined on Clip Army (${fmtDate(c.joined_at)})` : "Joined the campaign on Clip Army"} />
              <Check ok={pubBlocking.length === 0} warn label={pubBlocking.length ? `Publishing blocked until confirmed: ${pubBlocking.map((b) => b.field.replace(/_/g, " ")).join(", ")}` : "All publishing rules confirmed"} />
            </ul>
          </Card>
          <JobsCard campaignId={id} />
        </div>
      )}
      {tab === "rules" && <RulebookPanel campaignId={id} onChange={reload} />}
      {tab === "sources" && <SourcesPanel campaignId={id} />}
      {tab === "moments" && <MomentsTab campaignId={id} />}
      {tab === "clips" && <ClipsTab campaignId={id} />}
      {tab === "settings" && <SettingsTab c={c} onSaved={reload} />}
      {tab === "activity" && <ActivityTab campaignId={id} />}
    </>
  );
}

function Check({ ok, label, warn }: { ok: boolean; label: string; warn?: boolean }) {
  return (
    <li className="flex items-start gap-3">
      <span className={ok ? "text-accent" : warn ? "text-amber-300" : "text-ink-500"}>{ok ? "✓" : warn ? "!" : "○"}</span>
      <span className={ok ? "text-ink-200" : "text-ink-400"}>{label}</span>
    </li>
  );
}

function JobsCard({ campaignId }: { campaignId: string }) {
  const { data } = useApi<Job[]>(`/api/jobs?campaign_id=${campaignId}&limit=15`, { poll: 4000 });
  return (
    <Card title="Recent pipeline jobs">
      {!data?.length ? <div className="text-sm text-ink-500">No jobs yet.</div> : (
        <Table head={["Job", "Status", "Progress", "Updated"]}>
          {data.map((j) => (
            <tr key={j.id}>
              <Td><a href={`/settings?tab=jobs&job=${j.id}`} className="text-ink-200 hover:text-accent">{j.type}</a>
                {(j.progress_note || j.last_error) && <div className="max-w-lg truncate text-xs text-ink-500">{j.progress_note || j.last_error?.split("\n")[0]}</div>}</Td>
              <Td><Badge>{j.status}</Badge></Td>
              <Td className="w-40"><Progress value={j.progress} /></Td>
              <Td className="text-xs text-ink-500">{fmtDate(j.updated_at)}</Td>
            </tr>
          ))}
        </Table>
      )}
    </Card>
  );
}

function MomentsTab({ campaignId }: { campaignId: string }) {
  const [status, setStatus] = useState("");
  const { data, reload } = useApi<Moment[]>(`/api/moments?campaign_id=${campaignId}${status ? `&status=${status}` : ""}`, { poll: 10000 });
  return (
    <div className="space-y-4">
      <div className="flex gap-2">
        {["", "selected", "candidate", "rejected", "duplicate"].map((s) => (
          <Button key={s} variant={status === s ? "secondary" : "ghost"} onClick={() => setStatus(s)}>{s || "all"}</Button>
        ))}
      </div>
      {!data?.length ? <Empty title="No moments yet" /> : data.map((m) => <MomentCard key={m.id} m={m} compact onChange={reload} />)}
    </div>
  );
}

function ClipsTab({ campaignId }: { campaignId: string }) {
  const { data } = useApi<Clip[]>(`/api/clips?campaign_id=${campaignId}`, { poll: 8000 });
  return <ClipGrid clips={data} />;
}

function SettingsTab({ c, onSaved }: { c: Campaign; onSaved: () => void }) {
  const { data: accounts } = useApi<Account[]>("/api/accounts");
  const [s, setS] = useState(c.settings);
  const [budget, setBudget] = useState(c.budget_usd);
  const [msg, setMsg] = useState<string | null>(null);
  const allowed = c.rulebook?.data.allowed_platforms ?? [];

  async function save() {
    await api(`/api/campaigns/${c.id}`, { method: "PATCH", json: { settings: s, budget_usd: budget } });
    setMsg("Saved"); onSaved();
  }

  return (
    <div className="grid gap-6 lg:grid-cols-2">
      <Card title="Clip selection">
        <div className="grid gap-4 sm:grid-cols-2">
          <Field label="Clips per source video" hint="Quality over quantity: only moments above the bar are used.">
            <input type="number" min={1} max={20} className={inputCls} value={s.clips_per_source} onChange={(e) => setS({ ...s, clips_per_source: Number(e.target.value) })} />
          </Field>
          <Field label="Max clips in campaign"><input type="number" min={1} className={inputCls} value={s.max_clips} onChange={(e) => setS({ ...s, max_clips: Number(e.target.value) })} /></Field>
          <Field label="Minimum overall score (1–10)"><input type="number" step={0.1} min={1} max={10} className={inputCls} value={s.min_overall} onChange={(e) => setS({ ...s, min_overall: Number(e.target.value) })} /></Field>
          <Field label="AI budget (USD)" hint="Processing pauses when reached."><input type="number" min={1} className={inputCls} value={budget} onChange={(e) => setBudget(Number(e.target.value))} /></Field>
          <Field label="Delete source videos … days after campaign end">
            <input type="number" min={0} className={inputCls} value={s.retention_days_after_end} onChange={(e) => setS({ ...s, retention_days_after_end: Number(e.target.value) })} />
          </Field>
        </div>
      </Card>
      <Card title="Publishing">
        <div className="space-y-4">
          <Field label="Platforms for this campaign" hint="Only platforms allowed by the rulebook can be used.">
            <div className="flex flex-wrap gap-4">
              {["tiktok", "instagram", "youtube"].map((p) => (
                <label key={p} className={`flex items-center gap-2 text-sm ${allowed.includes(p) ? "" : "opacity-40"}`}>
                  <input type="checkbox" disabled={!allowed.includes(p)} checked={(s.platforms ?? []).includes(p) || (!s.platforms?.length && allowed.includes(p))}
                    onChange={(e) => {
                      const cur = s.platforms?.length ? s.platforms : allowed;
                      setS({ ...s, platforms: e.target.checked ? [...new Set([...cur, p])] : cur.filter((x) => x !== p) });
                    }} />
                  {PLATFORM_LABEL[p]}
                </label>
              ))}
            </div>
          </Field>
          {["tiktok", "instagram", "youtube"].filter((p) => allowed.includes(p)).map((p) => (
            <Field key={p} label={`${PLATFORM_LABEL[p]} account`}>
              <select className={inputCls} value={s.accounts?.[p] ?? ""} onChange={(e) => setS({ ...s, accounts: { ...(s.accounts ?? {}), [p]: e.target.value } })}>
                <option value="">— not connected —</option>
                {(accounts ?? []).filter((a) => a.platform === p).map((a) => <option key={a.id} value={a.id}>{a.display_name}</option>)}
              </select>
            </Field>
          ))}
          {["tiktok", "instagram", "youtube"].filter((p) => allowed.includes(p)).map((p) => (
            <Field key={`mode-${p}`} label={`${PLATFORM_LABEL[p]}: how to post`}>
              <select className={inputCls} value={s.publish_modes?.[p] ?? DEFAULT_MODES[p]}
                onChange={(e) => setS({ ...s, publish_modes: { ...DEFAULT_MODES, ...(s.publish_modes ?? {}), [p]: e.target.value } })}>
                <option value="direct">Public post through the API (needs an approved app)</option>
                {p === "tiktok" && <option value="draft">Draft in the TikTok inbox (you tap post)</option>}
                <option value="package">Send to my phone at the planned time (I post it)</option>
                <option value="private">Private upload (testing only)</option>
              </select>
            </Field>
          ))}
          <label className="flex items-start gap-3 rounded-xl bg-ink-850 p-3 text-sm">
            <input type="checkbox" className="mt-0.5" checked={s.auto_publish} onChange={(e) => setS({ ...s, auto_publish: e.target.checked })} />
            <span>Autopilot: plan every clip that passes QC and compliance into the posting schedule.
              <b className="text-ink-100"> Nothing is posted until you approve the clip</b> (Approvals page or Telegram).</span>
          </label>
        </div>
      </Card>
      <div className="lg:col-span-2 flex items-center gap-3">
        <Button variant="primary" onClick={save}>Save settings</Button>{msg && <span className="text-sm text-ink-400">{msg}</span>}
      </div>
    </div>
  );
}

const DEFAULT_MODES: Record<string, string> = { tiktok: "draft", instagram: "direct", youtube: "package" };

function ActivityTab({ campaignId }: { campaignId: string }) {
  const { data } = useApi<{ at: string; actor: string; action: string; entity_type: string; entity_id: string; data: Record<string, unknown> }[]>(`/api/audit?campaign_id=${campaignId}`, { poll: 10000 });
  return (
    <Card title="Audit trail">
      {!data?.length ? <div className="text-sm text-ink-500">Nothing yet.</div> : (
        <Table head={["When", "Actor", "Action", "Details"]}>
          {data.map((a, i) => (
            <tr key={i}>
              <Td className="whitespace-nowrap text-xs text-ink-500">{fmtDate(a.at)}</Td>
              <Td className="text-xs">{a.actor}</Td>
              <Td className="text-sm text-ink-200">{a.action}</Td>
              <Td className="max-w-xl truncate text-xs text-ink-500">{JSON.stringify(a.data)}</Td>
            </tr>
          ))}
        </Table>
      )}
    </Card>
  );
}

export default function CampaignDetail() {
  return <Suspense fallback={null}><CampaignDetailInner /></Suspense>;
}
