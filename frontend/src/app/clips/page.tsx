"use client";

import { useState } from "react";
import { useApi } from "@/lib/api";
import type { Campaign, Clip } from "@/lib/types";
import ClipGrid from "@/components/ClipGrid";
import { Button, ErrorBox, inputCls, PageHeader } from "@/components/ui";

const STATUSES = ["", "ready", "queued", "rendering", "qc", "failed", "duplicate"];

export default function ClipsPage() {
  const [status, setStatus] = useState("");
  const [campaign, setCampaign] = useState("");
  const { data: campaigns } = useApi<Campaign[]>("/api/campaigns");
  const qs = new URLSearchParams();
  if (status) qs.set("status", status);
  if (campaign) qs.set("campaign_id", campaign);
  const { data, error } = useApi<Clip[]>(`/api/clips?${qs}`, { poll: 8000 });
  return (
    <>
      <PageHeader title="Generated Clips"
        subtitle="Every clip is rendered at 1080×1920, checked by an independent QC pass and a compliance pass. Failed clips are never published." />
      <ErrorBox error={error} />
      <div className="mb-6 flex flex-wrap items-center gap-2">
        {STATUSES.map((s) => (
          <Button key={s} variant={status === s ? "secondary" : "ghost"} onClick={() => setStatus(s)}>{s || "all"}</Button>
        ))}
        <div className="flex-1" />
        <select className={`${inputCls} w-64`} value={campaign} onChange={(e) => setCampaign(e.target.value)}>
          <option value="">All campaigns</option>
          {(campaigns ?? []).map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}
        </select>
      </div>
      <ClipGrid clips={data} />
    </>
  );
}
