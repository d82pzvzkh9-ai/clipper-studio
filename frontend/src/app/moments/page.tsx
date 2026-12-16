"use client";

import { useState } from "react";
import { useApi } from "@/lib/api";
import type { Campaign, Moment } from "@/lib/types";
import MomentCard from "@/components/MomentCard";
import { Button, Empty, inputCls, PageHeader } from "@/components/ui";

export default function MomentsPage() {
  const [status, setStatus] = useState("selected");
  const [campaign, setCampaign] = useState("");
  const { data: campaigns } = useApi<Campaign[]>("/api/campaigns");
  const { data, reload } = useApi<Moment[]>(`/api/moments?${status ? `status=${status}&` : ""}${campaign ? `campaign_id=${campaign}` : ""}`, { poll: 10000 });
  return (
    <>
      <PageHeader title="Selected Moments" subtitle="Ranked by the 9-dimension score. Adjust timestamps, reject, or promote a candidate to a clip." />
      <div className="mb-6 flex flex-wrap items-center gap-2">
        {["selected", "candidate", "rejected", "duplicate", ""].map((s) => (
          <Button key={s} variant={status === s ? "secondary" : "ghost"} onClick={() => setStatus(s)}>{s || "all"}</Button>
        ))}
        <div className="flex-1" />
        <select className={`${inputCls} w-64`} value={campaign} onChange={(e) => setCampaign(e.target.value)}>
          <option value="">All campaigns</option>
          {(campaigns ?? []).map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}
        </select>
      </div>
      <div className="space-y-4">
        {!data?.length ? <Empty title="No moments here yet" /> : data.map((m) => <MomentCard key={m.id} m={m} compact onChange={reload} />)}
      </div>
    </>
  );
}
