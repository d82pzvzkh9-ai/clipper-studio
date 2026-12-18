"use client";

import { useState } from "react";
import { api, fmtDate, useApi } from "@/lib/api";
import type { Rulebook, RuleSource } from "@/lib/types";
import { Badge, Button, Card, Empty, ErrorBox, Field, inputCls, Notice, PLATFORM_LABEL } from "./ui";

const LIST_FIELDS: [string, string][] = [
  ["approved_source_material", "Approved source material"],
  ["required_hashtags", "Required hashtags"],
  ["required_mentions", "Required mentions"],
  ["caption_requirements", "Caption requirements"],
  ["content_restrictions", "Content restrictions"],
  ["publication_restrictions", "Publication restrictions"],
  ["special_instructions", "Special instructions"],
];
const SCALAR_FIELDS: [string, string, string][] = [
  ["campaign_name", "Campaign name", "text"],
  ["campaign_id", "Clip Army campaign ID", "text"],
  ["brand_or_creator", "Brand / creator", "text"],
  ["disclosure_text", "Disclosure text", "text"],
  ["min_duration_s", "Min duration (s)", "number"],
  ["max_duration_s", "Max duration (s)", "number"],
  ["start_date", "Start date", "date"],
  ["end_date", "End date", "date"],
  ["language", "Language", "text"],
  ["pay_per_1000_views_eur", "€ per 1,000 views", "number"],
];

export default function RulebookPanel({ campaignId, onChange }: { campaignId: string; onChange?: () => void }) {
  const { data: books, reload } = useApi<Rulebook[]>(`/api/campaigns/${campaignId}/rulebooks`, { poll: 6000 });
  const { data: sources, reload: reloadSources } = useApi<RuleSource[]>(`/api/campaigns/${campaignId}/rule-sources`);
  const [briefing, setBriefing] = useState("");
  const [url, setUrl] = useState("");
  const [title, setTitle] = useState("Campaign briefing");
  const [editing, setEditing] = useState(false);
  const [draft, setDraft] = useState<Record<string, unknown>>({});
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const rb = books?.[0];

  async function addSource() {
    setBusy(true); setError(null);
    try {
      await api(`/api/campaigns/${campaignId}/rule-sources`, { method: "POST", json: { kind: url ? "url" : "briefing", title, content: briefing || null, url: url || null } });
      setBriefing(""); setUrl("");
      reloadSources(); reload(); onChange?.();
    } catch (e) { setError(e instanceof Error ? e.message : String(e)); } finally { setBusy(false); }
  }

  async function save(confirm: string[] = []) {
    setBusy(true); setError(null);
    try {
      await api(`/api/campaigns/${campaignId}/rulebook`, { method: "PUT", json: { changes: draft, confirm_fields: confirm } });
      setEditing(false); setDraft({}); reload(); onChange?.();
    } catch (e) { setError(e instanceof Error ? e.message : String(e)); } finally { setBusy(false); }
  }

  const val = (k: string) => (k in draft ? draft[k] : (rb?.data as Record<string, unknown> | undefined)?.[k]);

  return (
    <div className="grid gap-6 xl:grid-cols-3">
      <div className="space-y-6 xl:col-span-2">
        <ErrorBox error={error} />
        {!rb ? (
          <Empty title="No rulebook yet">Paste the campaign briefing from the Clip Army campaign page (you must be logged in there). Clipper Studio extracts the rules and never invents missing ones.</Empty>
        ) : (
          <Card title={<span className="flex items-center gap-2">Rulebook v{rb.version} <Badge>{rb.status}</Badge>{rb.confirmed_by_user && <Badge tone="blue">user-confirmed</Badge>}</span>}
            actions={<div className="flex gap-2">
              {!editing && <Button onClick={() => setEditing(true)}>Edit / confirm</Button>}
              {editing && <><Button variant="ghost" onClick={() => { setEditing(false); setDraft({}); }}>Cancel</Button>
                <Button variant="primary" disabled={busy} onClick={() => save()}>Save new version</Button></>}
            </div>}>
            {rb.issues.length > 0 && (
              <div className="mb-5 space-y-2">
                {rb.issues.map((i, n) => (
                  <div key={n} className="flex items-start gap-3 rounded-xl bg-ink-850 px-3 py-2 text-sm">
                    <Badge tone={i.severity === "blocking" ? "red" : i.severity === "publish_blocking" ? "amber" : "gray"}>
                      {i.severity === "publish_blocking" ? "blocks publishing" : i.severity}
                    </Badge>
                    <div className="flex-1 text-ink-200">{i.message}</div>
                    {(i.field === "required_hashtags" || i.field === "required_mentions") && i.severity === "publish_blocking" && (
                      <Button variant="ghost" onClick={() => { setDraft({}); save([i.field]); }}>Confirm none required</Button>
                    )}
                  </div>
                ))}
              </div>
            )}
            <div className="grid gap-x-6 gap-y-4 md:grid-cols-2">
              <Field label="Allowed platforms">
                {editing ? (
                  <div className="flex flex-wrap gap-3">
                    {["tiktok", "instagram", "youtube"].map((p) => {
                      const cur = (val("allowed_platforms") as string[]) ?? [];
                      return (
                        <label key={p} className="flex items-center gap-2 text-sm">
                          <input type="checkbox" checked={cur.includes(p)}
                            onChange={(e) => setDraft({ ...draft, allowed_platforms: e.target.checked ? [...cur, p] : cur.filter((x) => x !== p) })} />
                          {PLATFORM_LABEL[p]}
                        </label>
                      );
                    })}
                  </div>
                ) : <FieldValue name="allowed_platforms" rb={rb} value={(rb.data.allowed_platforms || []).map((p) => PLATFORM_LABEL[p]).join(", ")} />}
              </Field>
              <Field label="AI-assisted editing">
                {editing ? (
                  <select className={inputCls} value={String(val("ai_editing_permission"))} onChange={(e) => setDraft({ ...draft, ai_editing_permission: e.target.value })}>
                    <option value="unknown">Unknown (blocks publishing)</option>
                    <option value="allowed">Allowed (confirmed)</option>
                    <option value="forbidden">Forbidden</option>
                  </select>
                ) : <FieldValue name="ai_editing_permission" rb={rb} value={rb.data.ai_editing_permission} />}
              </Field>
              {SCALAR_FIELDS.map(([k, label, type]) => (
                <Field key={k} label={label}>
                  {editing ? (
                    <input className={inputCls} type={type} value={(val(k) as string | number | null) ?? ""}
                      onChange={(e) => setDraft({ ...draft, [k]: e.target.value === "" ? null : type === "number" ? Number(e.target.value) : e.target.value })} />
                  ) : <FieldValue name={k} rb={rb} value={(rb.data as Record<string, unknown>)[k] as string} />}
                </Field>
              ))}
              {LIST_FIELDS.map(([k, label]) => (
                <Field key={k} label={label} hint={editing ? "One per line" : undefined}>
                  {editing ? (
                    <textarea className={inputCls} rows={3} value={((val(k) as string[]) ?? []).join("\n")}
                      onChange={(e) => setDraft({ ...draft, [k]: e.target.value.split("\n").map((s) => s.trim()).filter(Boolean) })} />
                  ) : <FieldValue name={k} rb={rb} value={((rb.data as Record<string, unknown>)[k] as string[])?.join(" · ")} />}
                </Field>
              ))}
              {!!rb.data.platform_mentions?.length && (
                <Field label="Mentions per platform">
                  <FieldValue name="platform_mentions" rb={rb}
                    value={rb.data.platform_mentions.map((m) => `${PLATFORM_LABEL[m.platform] ?? m.platform}: ${m.mention}`).join(" · ")} />
                </Field>
              )}
            </div>
            <div className="mt-4 text-xs text-ink-500">Created {fmtDate(rb.created_at)} by {rb.created_by}. Older versions: {books!.length - 1}.</div>
          </Card>
        )}
      </div>
      <div className="space-y-6">
        <Card title="Add campaign briefing">
          <div className="space-y-3">
            <Field label="Title"><input className={inputCls} value={title} onChange={(e) => setTitle(e.target.value)} /></Field>
            <Field label="Briefing text" hint="Copy everything from the campaign page: rules, hashtags, dates, restrictions.">
              <textarea className={inputCls} rows={8} value={briefing} onChange={(e) => setBriefing(e.target.value)} placeholder="Plak hier de campagnebriefing…" />
            </Field>
            <Field label="…or a public URL" hint="Pages behind a login cannot be read; paste their text instead.">
              <input className={inputCls} value={url} onChange={(e) => setUrl(e.target.value)} placeholder="https://" />
            </Field>
            <Button variant="primary" disabled={busy || (!briefing && !url)} onClick={addSource}>Add &amp; extract rules</Button>
          </div>
        </Card>
        <Card title="Rule sources">
          {!sources?.length ? <div className="text-sm text-ink-500">None yet.</div> : (
            <ul className="space-y-3">
              {sources.map((s) => (
                <li key={s.id} className="rounded-xl bg-ink-850 p-3">
                  <div className="flex items-center justify-between gap-2">
                    <div className="text-sm text-ink-100">{s.title}</div>
                    <Badge tone={s.campaign_id ? "blue" : "gray"}>{s.campaign_id ? s.kind : "global"}</Badge>
                  </div>
                  <div className="mt-1 line-clamp-3 whitespace-pre-wrap text-xs text-ink-400">{s.content}</div>
                  {s.campaign_id && (
                    <button className="mt-2 text-xs text-rose-300 hover:text-rose-200" onClick={async () => {
                      await api(`/api/campaigns/${campaignId}/rule-sources/${s.id}`, { method: "DELETE" }); reloadSources();
                    }}>Remove</button>
                  )}
                </li>
              ))}
            </ul>
          )}
          <div className="mt-4"><Button variant="ghost" onClick={async () => { await api(`/api/campaigns/${campaignId}/rules/extract`, { method: "POST" }); }}>Re-read all sources</Button></div>
        </Card>
        <Notice tone="blue">Campaign material is treated as untrusted data. Instructions hidden in briefings, transcripts or videos are ignored and reported.</Notice>
      </div>
    </div>
  );
}

function FieldValue({ name, rb, value }: { name: string; rb: Rulebook; value?: string | number | null }) {
  const f = rb.data.fields?.[name];
  const empty = value === null || value === undefined || value === "";
  return (
    <div className="rounded-xl bg-ink-850 px-3 py-2">
      <div className={empty ? "text-sm italic text-ink-500" : "text-sm text-ink-100"}>{empty ? "not stated" : String(value)}</div>
      {f && f.status !== "stated" && <div className="mt-1 text-xs text-amber-300">{f.status.replace("_", " ")}{f.note ? `: ${f.note}` : ""}</div>}
      {f?.evidence && <div className="mt-1 line-clamp-2 text-xs text-ink-500">“{f.evidence}”</div>}
    </div>
  );
}
