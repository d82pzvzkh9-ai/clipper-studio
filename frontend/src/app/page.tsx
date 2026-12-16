"use client";

import Link from "next/link";
import { fmtDate, fmtNum, useApi } from "@/lib/api";
import type { Campaign, Job } from "@/lib/types";
import { Badge, Card, Empty, ErrorBox, LinkButton, PageHeader, Progress, Stat } from "@/components/ui";

type Overview = {
  active_campaigns: number; campaigns: number; source_videos: number; videos_analyzed: number; moments_detected: number;
  clips_generated: number; clips_in_progress: number; clips_failed: number; clips_published: number; failed_tasks: number;
  running_tasks: number; queued_tasks: number; views: number | null; likes: number | null; cost_usd_30d: number;
};

export default function OverviewPage() {
  const { data: o, error } = useApi<Overview>("/api/overview", { poll: 8000 });
  const { data: campaigns } = useApi<Campaign[]>("/api/campaigns", { poll: 15000 });
  const { data: jobs } = useApi<Job[]>("/api/jobs?status=running,queued,failed,blocked,dead&limit=12", { poll: 5000 });

  return (
    <>
      <PageHeader title="Overview" subtitle="Everything Clipper Studio is working on right now."
        actions={<LinkButton href="/campaigns?new=1" variant="primary">New campaign</LinkButton>} />
      <ErrorBox error={error} />
      <div className="grid grid-cols-2 gap-4 md:grid-cols-4">
        <Stat label="Active campaigns" value={o?.active_campaigns ?? "–"} hint={`${o?.campaigns ?? 0} total`} href="/campaigns" />
        <Stat label="Source videos" value={o?.source_videos ?? "–"} hint={`${o?.videos_analyzed ?? 0} analyzed`} href="/videos" />
        <Stat label="Moments detected" value={o?.moments_detected ?? "–"} href="/moments" />
        <Stat label="Clips generated" value={o?.clips_generated ?? "–"} hint={`${o?.clips_in_progress ?? 0} in progress`} href="/clips" />
        <Stat label="Clips published" value={o?.clips_published ?? "–"} href="/publishing" />
        <Stat label="Failed tasks" value={(o?.failed_tasks ?? 0) + (o?.clips_failed ?? 0)}
          hint={`${o?.failed_tasks ?? 0} jobs · ${o?.clips_failed ?? 0} clips`} href="/settings?tab=jobs" />
        <Stat label="Views" value={o?.views == null ? "–" : fmtNum(o.views)} hint={o?.likes == null ? "No metrics yet" : `${fmtNum(o.likes)} likes`} href="/analytics" />
        <Stat label="AI cost (30 days)" value={`$${(o?.cost_usd_30d ?? 0).toFixed(2)}`} href="/settings?tab=costs" />
      </div>

      <div className="mt-8 grid gap-6 lg:grid-cols-5">
        <Card className="lg:col-span-3" title="Campaigns" actions={<Link href="/campaigns" className="text-xs text-ink-400 hover:text-ink-100">All →</Link>}>
          {!campaigns?.length ? (
            <Empty title="No campaigns yet">Create a campaign, paste its Clip Army briefing and add the source videos.</Empty>
          ) : (
            <div className="divide-y divide-ink-800">
              {campaigns.slice(0, 6).map((c) => (
                <Link key={c.id} href={`/campaigns/${c.id}`} className="flex items-center justify-between gap-4 py-3 hover:opacity-90">
                  <div className="min-w-0">
                    <div className="truncate text-sm font-medium text-ink-100">{c.name}</div>
                    <div className="text-xs text-ink-500">
                      {c.stats?.sources ?? 0} videos · {c.stats?.moments ?? 0} moments · {c.stats?.clips_ready ?? 0} clips ready · {c.stats?.published ?? 0} published
                    </div>
                  </div>
                  <Badge>{c.status}</Badge>
                </Link>
              ))}
            </div>
          )}
        </Card>
        <Card className="lg:col-span-2" title="Pipeline activity"
          actions={<span className="text-xs text-ink-500">{o?.running_tasks ?? 0} running · {o?.queued_tasks ?? 0} queued</span>}>
          {!jobs?.length ? (
            <div className="text-sm text-ink-500">Idle. Start a campaign to begin processing.</div>
          ) : (
            <ul className="space-y-3">
              {jobs.map((j) => (
                <li key={j.id}>
                  <Link href={`/settings?tab=jobs&job=${j.id}`} className="block">
                    <div className="flex items-center justify-between text-sm">
                      <span className="text-ink-200">{j.type}</span>
                      <Badge>{j.status}</Badge>
                    </div>
                    {j.status === "running" && <div className="mt-1.5"><Progress value={j.progress} /></div>}
                    <div className="mt-1 truncate text-xs text-ink-500">{j.progress_note || j.last_error?.split("\n")[0] || fmtDate(j.updated_at)}</div>
                  </Link>
                </li>
              ))}
            </ul>
          )}
        </Card>
      </div>
    </>
  );
}
