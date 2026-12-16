"use client";

import Link from "next/link";
import { fmtDate, useApi } from "@/lib/api";
import type { Job, Source } from "@/lib/types";
import { Badge, Card, Empty, PageHeader, Progress, Table, Td } from "@/components/ui";

const STAGES = ["source.ingest", "source.transcribe", "source.analyze", "campaign.select", "clip.render", "clip.qc", "clip.captions", "clip.compliance"];

export default function AnalysisPage() {
  const { data: jobs } = useApi<Job[]>("/api/jobs?limit=200", { poll: 4000 });
  const { data: sources } = useApi<Source[]>("/api/sources", { poll: 8000 });
  const active = (jobs ?? []).filter((j) => STAGES.includes(j.type) && ["running", "queued", "failed"].includes(j.status));
  const title = (j: Job) => {
    const sid = j.payload.source_id as string | undefined;
    return sid ? sources?.find((s) => s.id === sid)?.title ?? sid.slice(0, 8) : (j.payload.clip_id as string)?.slice(0, 8) ?? "";
  };

  return (
    <>
      <PageHeader title="AI Analysis" subtitle="Transcription, audio/visual signal extraction, moment detection and the editor pass, per video." />
      <Card title="In progress" className="mb-6">
        {!active.length ? <div className="text-sm text-ink-500">Nothing running.</div> : (
          <div className="space-y-4">
            {active.map((j) => (
              <div key={j.id}>
                <div className="flex items-center justify-between text-sm">
                  <span><span className="text-ink-100">{j.type.split(".")[1]}</span> <span className="text-ink-500">· {title(j)}</span></span>
                  <Badge>{j.status}</Badge>
                </div>
                <div className="mt-1.5"><Progress value={j.progress} /></div>
                <div className="mt-1 text-xs text-ink-500">{j.progress_note || j.last_error?.split("\n")[0]}</div>
              </div>
            ))}
          </div>
        )}
      </Card>
      <Card title="Videos">
        {!sources?.length ? <Empty title="No videos yet" /> : (
          <Table head={["Video", "Pipeline", "Status"]}>
            {sources.map((s) => {
              const order = ["pending", "ingesting", "ingested", "transcribing", "transcribed", "analyzing", "analyzed"];
              const idx = order.indexOf(s.status);
              return (
                <tr key={s.id}>
                  <Td><Link href={`/videos/${s.id}`} className="text-ink-100 hover:text-accent">{s.title}</Link></Td>
                  <Td>
                    <div className="flex items-center gap-1 text-xs">
                      {["Ingest", "Transcribe", "Analyze"].map((label, i) => {
                        const done = idx >= [2, 4, 6][i];
                        const doing = idx === [1, 3, 5][i];
                        return <span key={label} className={`rounded-md px-2 py-0.5 ${done ? "bg-accent/15 text-accent" : doing ? "bg-sky-400/15 text-sky-300" : "bg-ink-800 text-ink-500"}`}>{label}</span>;
                      })}
                    </div>
                  </Td>
                  <Td><Badge>{s.status}</Badge>{s.error && <div className="mt-1 max-w-sm truncate text-xs text-rose-300">{s.error}</div>}</Td>
                </tr>
              );
            })}
          </Table>
        )}
      </Card>
      <Card title="Recently finished" className="mt-6">
        <Table head={["Job", "Item", "Result", "Finished"]}>
          {(jobs ?? []).filter((j) => STAGES.includes(j.type) && j.finished_at).slice(0, 25).map((j) => (
            <tr key={j.id}>
              <Td>{j.type}</Td>
              <Td className="text-ink-400">{title(j)}</Td>
              <Td><Badge>{j.status}</Badge> <span className="text-xs text-ink-500">{j.status === "succeeded" ? JSON.stringify(j.result).slice(0, 80) : j.last_error?.split("\n")[0]}</span></Td>
              <Td className="text-xs text-ink-500">{fmtDate(j.finished_at)}</Td>
            </tr>
          ))}
        </Table>
      </Card>
    </>
  );
}
