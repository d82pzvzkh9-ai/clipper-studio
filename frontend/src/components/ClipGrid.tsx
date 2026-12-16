"use client";

import Link from "next/link";
import { fmtTime, mediaUrl } from "@/lib/api";
import type { Clip } from "@/lib/types";
import { Badge, Empty } from "./ui";

export default function ClipGrid({ clips }: { clips?: Clip[] }) {
  if (!clips?.length) return <Empty title="No clips yet">Clips appear here after moments are selected and rendered.</Empty>;
  return (
    <div className="grid grid-cols-2 gap-4 sm:grid-cols-3 lg:grid-cols-4 xl:grid-cols-5">
      {clips.map((c) => (
        <Link key={c.id} href={`/clips/${c.id}`} className="group overflow-hidden rounded-2xl border border-ink-800 bg-ink-900/70 transition hover:border-ink-600">
          <div className="relative aspect-[9/16] bg-ink-850">
            {c.render?.thumbnail_key ? (
              // eslint-disable-next-line @next/next/no-img-element
              <img src={mediaUrl(c.render.thumbnail_key)} alt="" className="h-full w-full object-cover transition group-hover:scale-[1.02]" />
            ) : <div className="grid h-full place-items-center text-xs text-ink-500">{c.status === "failed" ? "failed" : "rendering…"}</div>}
            <div className="absolute left-2 top-2"><Badge>{c.status}</Badge></div>
            {c.overall != null && <div className="absolute right-2 top-2 rounded-full bg-ink-950/80 px-2 py-0.5 text-xs font-semibold tabular-nums text-accent">{c.overall.toFixed(1)}</div>}
          </div>
          <div className="p-3">
            <div className="line-clamp-2 text-sm text-ink-100">{c.title ?? "Clip"}</div>
            <div className="mt-1 flex items-center gap-2 text-xs text-ink-500">
              <span className="tabular-nums">{fmtTime(c.render?.duration ?? c.end - c.start)}</span>
              {c.compliance_status !== "pending" && <Badge>{c.compliance_status}</Badge>}
              {c.publication_status !== "none" && <Badge>{c.publication_status}</Badge>}
            </div>
          </div>
        </Link>
      ))}
    </div>
  );
}
