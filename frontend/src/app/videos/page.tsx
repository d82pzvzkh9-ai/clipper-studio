"use client";

import Link from "next/link";
import { fmtDate, fmtTime, useApi } from "@/lib/api";
import type { Campaign, Source } from "@/lib/types";
import { Badge, Card, Empty, PageHeader, Table, Td } from "@/components/ui";

export default function VideoLibrary() {
  const { data } = useApi<Source[]>("/api/sources", { poll: 8000 });
  const { data: campaigns } = useApi<Campaign[]>("/api/campaigns");
  const name = (id: string) => campaigns?.find((c) => c.id === id)?.name ?? "…";
  return (
    <>
      <PageHeader title="Video Library" subtitle="All source videos across campaigns. Add videos from a campaign's Source videos tab." />
      {!data?.length ? <Empty title="No source videos yet" /> : (
        <Card>
          <Table head={["Video", "Campaign", "Length", "Resolution", "Status", "Campaign material", "Added"]}>
            {data.map((s) => (
              <tr key={s.id} className="hover:bg-ink-850/50">
                <Td><Link href={`/videos/${s.id}`} className="text-ink-100 hover:text-accent">{s.title}</Link></Td>
                <Td><Link href={`/campaigns/${s.campaign_id}`} className="text-ink-400 hover:text-ink-100">{name(s.campaign_id)}</Link></Td>
                <Td className="tabular-nums">{fmtTime(s.duration)}</Td>
                <Td className="text-ink-400">{s.width ? `${s.width}×${s.height} @${Math.round(s.fps ?? 0)}` : "–"}</Td>
                <Td><Badge>{s.status}</Badge></Td>
                <Td>{s.approved_source ? <Badge tone="green">confirmed</Badge> : <Badge tone="amber">not confirmed</Badge>}</Td>
                <Td className="text-xs text-ink-500">{fmtDate(s.created_at)}</Td>
              </tr>
            ))}
          </Table>
        </Card>
      )}
    </>
  );
}
