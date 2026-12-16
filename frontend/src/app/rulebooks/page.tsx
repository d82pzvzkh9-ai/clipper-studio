"use client";

import Link from "next/link";
import { fmtDate, useApi } from "@/lib/api";
import type { Campaign } from "@/lib/types";
import { Badge, Card, Empty, ErrorBox, Notice, PageHeader, Table, Td } from "@/components/ui";

export default function RulebooksPage() {
  const { data, error } = useApi<Campaign[]>("/api/campaigns", { poll: 15000 });
  return (
    <>
      <PageHeader title="Campaign Rulebooks"
        subtitle="Each campaign has a versioned rulebook built only from the briefing and the Clip Army terms. Missing, unclear or contradictory rules block the pipeline." />
      <div className="mb-6">
        <Notice tone="blue">
          The Clip Army terms are always applied as a baseline: only released material, your own edit, the creator stays recognisable,
          visible ad disclosure, no view bots. AI editing permission is “unknown” until a briefing says so, which blocks publishing.
        </Notice>
      </div>
      <ErrorBox error={error} />
      <Card>
        {!data?.length ? <Empty title="No campaigns yet"><Link className="text-accent underline" href="/campaigns">Create a campaign</Link></Empty> : (
          <Table head={["Campaign", "Rulebook", "Version", "Blocking issues", "AI editing", "Platforms", "Checked"]}>
            {data.map((c) => {
              const rb = c.rulebook;
              const blocking = rb?.issues.filter((i) => i.severity !== "warning").length ?? 0;
              return (
                <tr key={c.id}>
                  <Td><Link className="text-ink-100 hover:text-accent" href={`/campaigns/${c.id}?tab=rules`}>{c.name}</Link></Td>
                  <Td>{rb ? <Badge>{rb.status}</Badge> : <Badge tone="amber">missing</Badge>}</Td>
                  <Td className="tabular-nums">{rb ? `v${rb.version}` : "–"}</Td>
                  <Td>{rb ? (blocking ? <span className="text-amber-300">{blocking}</span> : <span className="text-emerald-300">0</span>) : "–"}</Td>
                  <Td>{rb ? <Badge tone={rb.data.ai_editing_permission === "allowed" ? "green" : rb.data.ai_editing_permission === "forbidden" ? "red" : "amber"}>{rb.data.ai_editing_permission}</Badge> : "–"}</Td>
                  <Td className="text-ink-400">{rb?.data.allowed_platforms.join(", ") || "–"}</Td>
                  <Td className="text-ink-500">{fmtDate(c.rules_checked_at)}</Td>
                </tr>
              );
            })}
          </Table>
        )}
      </Card>
    </>
  );
}
