"use client";

import Link from "next/link";
import { useState } from "react";
import { fmtNum, useApi } from "@/lib/api";
import type { Campaign } from "@/lib/types";
import { SCORE_LABELS } from "@/components/MomentCard";
import { Card, Empty, ErrorBox, inputCls, Notice, PageHeader, PLATFORM_LABEL, Stat, Table, Td } from "@/components/ui";

type Analytics = {
  clips_with_metrics: number;
  by_platform: { platform: string; clips: number; views: number; likes: number; comments: number; shares: number }[];
  by_category: { category: string; clips: number; views: number; avg_performance: number; avg_engagement_rate: number }[];
  top_clips: { clip_id: string; platform: string; category: string | null; views: number; likes: number; comments: number;
    shares: number; engagement_rate: number; retention: number | null; overall: number; performance: number }[];
  score_vs_performance: { overall: number; performance: number; platform: string }[];
  learning: { n: number; category_bonus: Record<string, number>; weights: Record<string, number>; insights: string | null };
  publication_status: Record<string, number>;
  costs_by_purpose: Record<string, number>;
};

const PLATFORM_COLOR: Record<string, string> = { tiktok: "#d4fb6e", instagram: "#f0abfc", youtube: "#7dd3fc" };

function Scatter({ points }: { points: Analytics["score_vs_performance"] }) {
  const W = 520, H = 240, P = 32;
  const xs = points.map((p) => p.overall), ys = points.map((p) => p.performance);
  const x0 = Math.min(5, ...xs), x1 = Math.max(10, ...xs);
  const y0 = Math.min(-1, ...ys), y1 = Math.max(1, ...ys);
  const sx = (v: number) => P + ((v - x0) / (x1 - x0)) * (W - 2 * P);
  const sy = (v: number) => H - P - ((v - y0) / (y1 - y0)) * (H - 2 * P);
  return (
    <svg viewBox={`0 0 ${W} ${H}`} className="w-full" role="img" aria-label="Predicted score versus actual performance">
      <line x1={P} x2={W - P} y1={sy(0)} y2={sy(0)} stroke="#2a2f3a" strokeDasharray="3 4" />
      <line x1={P} x2={P} y1={P} y2={H - P} stroke="#2a2f3a" />
      <text x={W / 2} y={H - 6} textAnchor="middle" fontSize="11" fill="#7c8496">predicted overall score</text>
      <text x={10} y={H / 2} fontSize="11" fill="#7c8496" transform={`rotate(-90 10 ${H / 2})`} textAnchor="middle">performance</text>
      {[x0, (x0 + x1) / 2, x1].map((v) => <text key={v} x={sx(v)} y={H - P + 14} fontSize="10" fill="#5b6273" textAnchor="middle">{v.toFixed(1)}</text>)}
      {points.map((p, i) => <circle key={i} cx={sx(p.overall)} cy={sy(p.performance)} r={4} fill={PLATFORM_COLOR[p.platform] ?? "#9ca3af"} fillOpacity={0.85} />)}
    </svg>
  );
}

export default function AnalyticsPage() {
  const [campaign, setCampaign] = useState("");
  const { data: campaigns } = useApi<Campaign[]>("/api/campaigns");
  const { data, error } = useApi<Analytics>(`/api/analytics${campaign ? `?campaign_id=${campaign}` : ""}`, { poll: 60000 });
  const totals = (data?.by_platform ?? []).reduce((a, p) => ({ views: a.views + p.views, likes: a.likes + p.likes, comments: a.comments + p.comments, shares: a.shares + p.shares }),
    { views: 0, likes: 0, comments: 0, shares: 0 });
  const spend = Object.values(data?.costs_by_purpose ?? {}).reduce((a, b) => a + b, 0);

  return (
    <>
      <PageHeader title="Analytics" subtitle="Metrics come from the platform APIs for connected accounts. Nothing here is estimated or simulated."
        actions={
          <select className={`${inputCls} w-64`} value={campaign} onChange={(e) => setCampaign(e.target.value)}>
            <option value="">All campaigns</option>
            {(campaigns ?? []).map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}
          </select>
        } />
      <ErrorBox error={error} />
      <div className="mb-6 grid grid-cols-2 gap-4 lg:grid-cols-5">
        <Stat label="Views" value={fmtNum(totals.views)} />
        <Stat label="Likes" value={fmtNum(totals.likes)} />
        <Stat label="Comments" value={fmtNum(totals.comments)} />
        <Stat label="Shares" value={fmtNum(totals.shares)} />
        <Stat label="AI spend" value={`$${spend.toFixed(2)}`} href="/settings?tab=costs" />
      </div>

      {data && data.clips_with_metrics === 0 && (
        <div className="mb-6"><Notice tone="blue">No metrics yet. They are collected hourly for posts uploaded through a connected account. Packages uploaded by hand have no API metrics.</Notice></div>
      )}

      <div className="grid gap-6 lg:grid-cols-2">
        <Card title="Predicted score vs. real performance">
          {data?.score_vs_performance.length ? <Scatter points={data.score_vs_performance} /> : <Empty title="Not enough data" />}
          <div className="mt-2 flex gap-4 text-xs text-ink-400">
            {Object.entries(PLATFORM_COLOR).map(([k, c]) => <span key={k} className="flex items-center gap-1.5"><span className="h-2 w-2 rounded-full" style={{ background: c }} />{PLATFORM_LABEL[k]}</span>)}
          </div>
        </Card>
        <Card title="Learning loop">
          {data?.learning.insights ? <p className="mb-4 text-sm text-ink-200">{data.learning.insights}</p>
            : <p className="mb-4 text-sm text-ink-500">Weights adapt after enough published clips have metrics ({data?.learning.n ?? 0} so far). Until then the default weights are used.</p>}
          <div className="grid grid-cols-1 gap-x-6 gap-y-1.5 sm:grid-cols-2">
            {Object.entries(SCORE_LABELS).map(([k, label]) => (
              <div key={k} className="flex justify-between text-sm"><span className="text-ink-400">{label}</span><span className="tabular-nums text-ink-200">{(data?.learning.weights[k] ?? 0).toFixed(3)}</span></div>
            ))}
          </div>
        </Card>
        <Card title="By platform">
          {!data?.by_platform.length ? <Empty title="No data" /> : (
            <Table head={["Platform", "Clips", "Views", "Likes", "Comments", "Shares"]}>
              {data.by_platform.map((p) => (
                <tr key={p.platform}><Td>{PLATFORM_LABEL[p.platform]}</Td><Td>{p.clips}</Td><Td>{fmtNum(p.views)}</Td><Td>{fmtNum(p.likes)}</Td><Td>{fmtNum(p.comments)}</Td><Td>{fmtNum(p.shares)}</Td></tr>
              ))}
            </Table>
          )}
        </Card>
        <Card title="By moment type">
          {!data?.by_category.length ? <Empty title="No data" /> : (
            <Table head={["Type", "Clips", "Views", "Perf.", "Engagement"]}>
              {data.by_category.map((c) => (
                <tr key={c.category}><Td>{c.category}</Td><Td>{c.clips}</Td><Td>{fmtNum(c.views)}</Td><Td className="tabular-nums">{c.avg_performance.toFixed(2)}</Td><Td>{(c.avg_engagement_rate * 100).toFixed(1)}%</Td></tr>
              ))}
            </Table>
          )}
        </Card>
      </div>

      <Card title="Top clips" className="mt-6">
        {!data?.top_clips.length ? <Empty title="No data" /> : (
          <Table head={["Clip", "Platform", "Type", "Views", "Engagement", "Retention", "Score", "Perf."]}>
            {data.top_clips.map((c) => (
              <tr key={`${c.clip_id}-${c.platform}`}>
                <Td><Link className="text-accent hover:underline" href={`/clips/${c.clip_id}`}>{c.clip_id.slice(0, 8)}</Link></Td>
                <Td>{PLATFORM_LABEL[c.platform]}</Td><Td>{c.category ?? "–"}</Td><Td>{fmtNum(c.views)}</Td>
                <Td>{(c.engagement_rate * 100).toFixed(1)}%</Td><Td>{c.retention != null ? `${(c.retention * 100).toFixed(0)}%` : "–"}</Td>
                <Td className="tabular-nums">{c.overall?.toFixed(1)}</Td><Td className="tabular-nums">{c.performance.toFixed(2)}</Td>
              </tr>
            ))}
          </Table>
        )}
      </Card>
    </>
  );
}
