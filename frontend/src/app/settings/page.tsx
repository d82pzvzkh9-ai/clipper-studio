"use client";

import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { Suspense, useState } from "react";
import { api, fmtDate, useApi } from "@/lib/api";
import type { Job } from "@/lib/types";
import { Badge, Button, Card, Empty, ErrorBox, PageHeader, PLATFORM_LABEL, Progress, Table, Tabs, Td } from "@/components/ui";

type SettingsStatus = {
  environment: string;
  ai: { anthropic_configured: boolean; model: string; fast_model: string };
  transcription: { provider: string; openai_configured: boolean; local_model: string };
  storage: { backend: string };
  encryption_configured: boolean;
  auth_enabled: boolean;
  notify_webhook_configured: boolean;
  default_campaign_budget_usd: number;
  platforms: Record<string, { configured: boolean; setup: string; scopes: string[] }>;
};
type Cost = { provider: string; model: string; purpose: string; cost_usd: number; calls: number };
type LogRow = { at: string; level: string; message: string; job_id: string | null; campaign_id: string | null };
type AuditRow = { at: string; actor: string; action: string; entity_type: string; entity_id: string; data: Record<string, unknown> };

function Row({ label, ok, children }: { label: string; ok: boolean; children?: React.ReactNode }) {
  return (
    <div className="flex items-start justify-between gap-4 border-b border-ink-800/70 py-3 last:border-0">
      <div>
        <div className="text-sm text-ink-200">{label}</div>
        {children && <div className="mt-0.5 text-xs text-ink-500">{children}</div>}
      </div>
      <Badge tone={ok ? "green" : "amber"}>{ok ? "configured" : "not set"}</Badge>
    </div>
  );
}

function Integrations() {
  const { data: s, error } = useApi<SettingsStatus>("/api/settings");
  if (error) return <ErrorBox error={error} />;
  if (!s) return null;
  return (
    <div className="grid gap-6 lg:grid-cols-2">
      <Card title="AI and transcription">
        <Row label="Anthropic API key" ok={s.ai.anthropic_configured}>ANTHROPIC_API_KEY · models {s.ai.model} / {s.ai.fast_model}</Row>
        <Row label="Transcription" ok={s.transcription.provider === "local" || s.transcription.openai_configured}>
          {s.transcription.provider === "openai" ? "OpenAI whisper-1 (OPENAI_API_KEY)" : `Local faster-whisper (${s.transcription.local_model})`}
        </Row>
        <div className="pt-3 text-xs text-ink-500">Default budget per campaign: ${s.default_campaign_budget_usd}. AI calls stop when a campaign reaches its budget.</div>
      </Card>
      <Card title="Security and storage">
        <Row label="Sign-in" ok={s.auth_enabled}>ADMIN_PASSWORD or ADMIN_TOKEN. Without it the API is open (development only).</Row>
        <Row label="Token encryption" ok={s.encryption_configured}>ENCRYPTION_KEY (Fernet) encrypts platform tokens at rest.</Row>
        <Row label="Storage" ok>{s.storage.backend === "s3" ? "S3-compatible bucket" : "Local disk"}</Row>
        <Row label="Alert webhook" ok={s.notify_webhook_configured}>NOTIFY_WEBHOOK_URL receives warnings and errors (n8n, Slack, …).</Row>
        <div className="pt-3 text-xs text-ink-500">Environment: {s.environment}. Secrets are read from environment variables and never shown here.</div>
      </Card>
      <Card title="Platforms" className="lg:col-span-2">
        {Object.entries(s.platforms).map(([k, p]) => (
          <Row key={k} label={PLATFORM_LABEL[k] ?? k} ok={p.configured}>{p.configured ? `Scopes: ${p.scopes.join(", ")}` : p.setup}</Row>
        ))}
        <div className="pt-3 text-xs text-ink-500">Connect accounts on the <Link className="text-accent underline" href="/publishing">Publishing</Link> page.</div>
      </Card>
    </div>
  );
}

function JobDetail({ id, onClose }: { id: string; onClose: () => void }) {
  const { data: j, reload, error } = useApi<Job>(`/api/jobs/${id}`, { poll: 4000 });
  const [err, setErr] = useState<string | null>(null);
  async function act(action: "retry" | "cancel") {
    setErr(null);
    try { await api(`/api/jobs/${id}/${action}`, { method: "POST" }); reload(); } catch (e) { setErr(e instanceof Error ? e.message : String(e)); }
  }
  if (error) return <ErrorBox error={error} />;
  if (!j) return null;
  return (
    <Card title={<>{j.type} <span className="text-ink-500">· {j.id.slice(0, 8)}</span></>}
      actions={<div className="flex gap-2">
        {["failed", "dead", "blocked", "cancelled"].includes(j.status) && <Button onClick={() => act("retry")}>Retry</Button>}
        {["queued", "running", "blocked"].includes(j.status) && <Button variant="danger" onClick={() => act("cancel")}>Cancel</Button>}
        <Button variant="ghost" onClick={onClose}>Close</Button>
      </div>}>
      <ErrorBox error={err} />
      <div className="mb-4 flex flex-wrap items-center gap-3 text-sm">
        <Badge>{j.status}</Badge>
        <span className="text-ink-400">attempt {j.attempts}/{j.max_attempts}</span>
        {j.campaign_id && <Link className="text-accent hover:underline" href={`/campaigns/${j.campaign_id}`}>campaign</Link>}
        <span className="text-ink-500">updated {fmtDate(j.updated_at)}</span>
      </div>
      {j.status === "running" && <div className="mb-4"><Progress value={j.progress} /><div className="mt-1 text-xs text-ink-500">{j.progress_note}</div></div>}
      {j.last_error && <pre className="mb-4 whitespace-pre-wrap rounded-lg bg-rose-500/5 p-3 text-xs text-rose-200">{j.last_error}</pre>}
      <div className="grid gap-4 md:grid-cols-2">
        <div><div className="mb-1 text-xs text-ink-500">Payload</div><pre className="overflow-x-auto rounded-lg bg-ink-950 p-3 text-xs text-ink-300">{JSON.stringify(j.payload, null, 2)}</pre></div>
        <div><div className="mb-1 text-xs text-ink-500">Result</div><pre className="overflow-x-auto rounded-lg bg-ink-950 p-3 text-xs text-ink-300">{JSON.stringify(j.result, null, 2)}</pre></div>
      </div>
      <div className="mt-4 mb-1 text-xs text-ink-500">Log</div>
      <div className="scroll-thin max-h-72 overflow-y-auto rounded-lg bg-ink-950 p-3 font-mono text-xs">
        {!j.logs?.length && <div className="text-ink-500">No log lines.</div>}
        {j.logs?.map((l, i) => (
          <div key={i} className={l.level === "error" ? "text-rose-300" : l.level === "warning" ? "text-amber-300" : "text-ink-300"}>
            <span className="text-ink-600">{new Date(l.at).toLocaleTimeString()}</span> {l.message}
          </div>
        ))}
      </div>
    </Card>
  );
}

function Jobs({ jobId, setJobId }: { jobId: string | null; setJobId: (id: string | null) => void }) {
  const [status, setStatus] = useState("");
  const { data, error } = useApi<Job[]>(`/api/jobs?limit=200${status ? `&status=${status}` : ""}`, { poll: 5000 });
  return (
    <div className="space-y-6">
      {jobId && <JobDetail id={jobId} onClose={() => setJobId(null)} />}
      <div className="flex flex-wrap gap-2">
        {[["", "all"], ["running,queued", "active"], ["failed,dead", "failed"], ["blocked", "blocked"], ["succeeded", "done"]].map(([v, l]) => (
          <Button key={v} variant={status === v ? "secondary" : "ghost"} onClick={() => setStatus(v)}>{l}</Button>
        ))}
      </div>
      <ErrorBox error={error} />
      <Card>
        {!data?.length ? <Empty title="No jobs" /> : (
          <Table head={["Type", "Status", "Progress", "Attempts", "Updated", ""]}>
            {data.map((j) => (
              <tr key={j.id} className={j.id === jobId ? "bg-ink-800/40" : undefined}>
                <Td className="font-mono text-xs text-ink-200">{j.type}</Td>
                <Td><Badge>{j.status}</Badge></Td>
                <Td className="w-48">{j.status === "running" ? <Progress value={j.progress} /> : <span className="line-clamp-1 text-xs text-rose-300">{j.last_error}</span>}</Td>
                <Td className="tabular-nums text-ink-400">{j.attempts}/{j.max_attempts}</Td>
                <Td className="text-ink-500">{fmtDate(j.updated_at)}</Td>
                <Td><Button variant="ghost" onClick={() => setJobId(j.id)}>Details</Button></Td>
              </tr>
            ))}
          </Table>
        )}
      </Card>
    </div>
  );
}

function Logs() {
  const [level, setLevel] = useState("");
  const { data } = useApi<LogRow[]>(`/api/logs?limit=300${level ? `&level=${level}` : ""}`, { poll: 8000 });
  return (
    <>
      <div className="mb-4 flex gap-2">
        {["", "info", "warning", "error"].map((l) => <Button key={l} variant={level === l ? "secondary" : "ghost"} onClick={() => setLevel(l)}>{l || "all"}</Button>)}
      </div>
      <Card>
        <div className="scroll-thin max-h-[60vh] overflow-y-auto font-mono text-xs">
          {!data?.length && <Empty title="No log entries" />}
          {data?.map((l, i) => (
            <div key={i} className={`border-b border-ink-800/50 py-1.5 ${l.level === "error" ? "text-rose-300" : l.level === "warning" ? "text-amber-300" : "text-ink-300"}`}>
              <span className="text-ink-600">{fmtDate(l.at)}</span> {l.message}
              {l.job_id && <Link className="ml-2 text-ink-500 hover:text-accent" href={`/settings?tab=jobs&job=${l.job_id}`}>job</Link>}
            </div>
          ))}
        </div>
      </Card>
    </>
  );
}

function Costs() {
  const { data } = useApi<Cost[]>("/api/costs");
  const total = (data ?? []).reduce((a, c) => a + c.cost_usd, 0);
  return (
    <Card title={<>AI spend · <span className="text-ink-100">${total.toFixed(4)}</span></>}>
      {!data?.length ? <Empty title="No paid API calls yet" /> : (
        <Table head={["Provider", "Model", "Purpose", "Calls", "Cost (USD)"]}>
          {data.sort((a, b) => b.cost_usd - a.cost_usd).map((c, i) => (
            <tr key={i}><Td>{c.provider}</Td><Td className="font-mono text-xs">{c.model}</Td><Td>{c.purpose}</Td><Td className="tabular-nums">{c.calls}</Td><Td className="tabular-nums">${c.cost_usd.toFixed(4)}</Td></tr>
          ))}
        </Table>
      )}
    </Card>
  );
}

function Audit() {
  const { data } = useApi<AuditRow[]>("/api/audit?limit=300", { poll: 15000 });
  return (
    <Card>
      {!data?.length ? <Empty title="No audit entries" /> : (
        <Table head={["When", "Actor", "Action", "Entity", "Details"]}>
          {data.map((a, i) => (
            <tr key={i}>
              <Td className="whitespace-nowrap text-ink-500">{fmtDate(a.at)}</Td><Td>{a.actor}</Td><Td className="font-mono text-xs">{a.action}</Td>
              <Td className="text-ink-400">{a.entity_type} {a.entity_id?.slice(0, 8)}</Td>
              <Td className="max-w-md truncate font-mono text-xs text-ink-500">{JSON.stringify(a.data)}</Td>
            </tr>
          ))}
        </Table>
      )}
    </Card>
  );
}

function SettingsInner() {
  const q = useSearchParams();
  const router = useRouter();
  const tab = q.get("tab") ?? "integrations";
  const jobId = q.get("job");
  const go = (params: Record<string, string | null>) => {
    const next = new URLSearchParams(q.toString());
    for (const [k, v] of Object.entries(params)) { if (v) next.set(k, v); else next.delete(k); }
    router.replace(`/settings?${next}`);
  };
  return (
    <>
      <Tabs value={tab} onChange={(t) => go({ tab: t, job: null })} tabs={[
        { id: "integrations", label: "Integrations" }, { id: "jobs", label: "Jobs" }, { id: "logs", label: "Logs" },
        { id: "costs", label: "Costs" }, { id: "audit", label: "Audit trail" },
      ]} />
      {tab === "integrations" && <Integrations />}
      {tab === "jobs" && <Jobs jobId={jobId} setJobId={(id) => go({ job: id })} />}
      {tab === "logs" && <Logs />}
      {tab === "costs" && <Costs />}
      {tab === "audit" && <Audit />}
    </>
  );
}

export default function SettingsPage() {
  return (
    <>
      <PageHeader title="Settings" subtitle="Integrations, background jobs, logs, AI spend and the audit trail." />
      <Suspense fallback={null}><SettingsInner /></Suspense>
    </>
  );
}
