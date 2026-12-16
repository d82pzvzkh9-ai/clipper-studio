"use client";

import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { Suspense, useState } from "react";
import { api, fmtDate, useApi } from "@/lib/api";
import type { Campaign } from "@/lib/types";
import { Badge, Button, Card, Empty, ErrorBox, Field, inputCls, PageHeader, Table, Td } from "@/components/ui";

function CampaignsPageInner() {
  const { data, error } = useApi<Campaign[]>("/api/campaigns", { poll: 10000 });
  const params = useSearchParams();
  const router = useRouter();
  const [creating, setCreating] = useState(params.get("new") === "1");
  const [name, setName] = useState("");
  const [caId, setCaId] = useState("");
  const [brand, setBrand] = useState("");
  const [err, setErr] = useState<string | null>(null);


  async function create() {
    setErr(null);
    try {
      const c = await api<Campaign>("/api/campaigns", { method: "POST", json: { name, clip_army_campaign_id: caId || null, brand: brand || null } });
      router.push(`/campaigns/${c.id}?tab=rules`);
    } catch (e) { setErr(e instanceof Error ? e.message : String(e)); }
  }

  return (
    <>
      <PageHeader title="Campaigns" subtitle="One campaign per Clip Army campaign you joined."
        actions={<Button variant="primary" onClick={() => setCreating(true)}>New campaign</Button>} />
      <ErrorBox error={error || err} />
      {creating && (
        <Card className="mb-6" title="New campaign">
          <div className="grid gap-4 md:grid-cols-3">
            <Field label="Name"><input className={inputCls} value={name} onChange={(e) => setName(e.target.value)} placeholder="Sportpoeder Podcast" autoFocus /></Field>
            <Field label="Clip Army campaign ID (optional)"><input className={inputCls} value={caId} onChange={(e) => setCaId(e.target.value)} /></Field>
            <Field label="Brand / creator (optional)"><input className={inputCls} value={brand} onChange={(e) => setBrand(e.target.value)} /></Field>
          </div>
          <div className="mt-4 flex gap-2">
            <Button variant="primary" disabled={!name} onClick={create}>Create &amp; add briefing</Button>
            <Button variant="ghost" onClick={() => setCreating(false)}>Cancel</Button>
          </div>
        </Card>
      )}
      {!data?.length ? <Empty title="No campaigns yet">Create one to get started.</Empty> : (
        <Card>
          <Table head={["Campaign", "Status", "Rulebook", "Videos", "Moments", "Clips", "Published", "AI cost", "Ends"]}>
            {data.map((c) => (
              <tr key={c.id} className="hover:bg-ink-850/50">
                <Td><Link href={`/campaigns/${c.id}`} className="font-medium text-ink-100 hover:text-accent">{c.name}</Link>
                  {c.brand && <div className="text-xs text-ink-500">{c.brand}</div>}</Td>
                <Td><Badge>{c.status}</Badge></Td>
                <Td>{c.rulebook_status ? <Badge>{c.rulebook_status}</Badge> : <span className="text-xs text-ink-500">missing</span>}</Td>
                <Td className="tabular-nums">{c.stats?.sources_analyzed}/{c.stats?.sources}</Td>
                <Td className="tabular-nums">{c.stats?.moments}</Td>
                <Td className="tabular-nums">{c.stats?.clips_ready}{c.stats?.clips_failed ? <span className="text-rose-300"> · {c.stats.clips_failed} failed</span> : null}</Td>
                <Td className="tabular-nums">{c.stats?.published}</Td>
                <Td className="tabular-nums text-ink-400">${c.stats?.cost_usd.toFixed(2)} / {c.budget_usd}</Td>
                <Td className="text-ink-400">{c.end_date ? fmtDate(c.end_date).split(",")[0] : "–"}</Td>
              </tr>
            ))}
          </Table>
        </Card>
      )}
    </>
  );
}

export default function CampaignsPage() {
  return <Suspense fallback={null}><CampaignsPageInner /></Suspense>;
}
