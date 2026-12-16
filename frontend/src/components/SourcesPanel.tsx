"use client";

import Link from "next/link";
import { useState } from "react";
import { api, fmtTime, getToken, useApi } from "@/lib/api";
import type { Source } from "@/lib/types";
import { Badge, Button, Card, Empty, ErrorBox, Field, inputCls, Progress, Table, Td } from "./ui";

// Large uploads go straight to the API when NEXT_PUBLIC_DIRECT_API_URL is set (the Next.js proxy buffers bodies).
// In production, route /api/* to the API at the reverse proxy and leave this empty.
const UPLOAD_BASE = process.env.NEXT_PUBLIC_DIRECT_API_URL ?? "";

export default function SourcesPanel({ campaignId }: { campaignId: string }) {
  const { data: sources, reload } = useApi<Source[]>(`/api/sources?campaign_id=${campaignId}`, { poll: 5000 });
  const [approved, setApproved] = useState(false);
  const [url, setUrl] = useState("");
  const [upload, setUpload] = useState<number | null>(null);
  const [error, setError] = useState<string | null>(null);

  function uploadFiles(files: FileList | null) {
    if (!files?.length) return;
    setError(null);
    const queue = Array.from(files);
    const next = () => {
      const f = queue.shift();
      if (!f) { setUpload(null); reload(); return; }
      const fd = new FormData();
      fd.append("file", f);
      fd.append("approved_source", String(approved));
      fd.append("title", f.name);
      const xhr = new XMLHttpRequest();
      xhr.open("POST", `${UPLOAD_BASE}/api/campaigns/${campaignId}/sources/upload`);
      const t = getToken();
      if (t) xhr.setRequestHeader("Authorization", `Bearer ${t}`);
      xhr.upload.onprogress = (e) => e.lengthComputable && setUpload(e.loaded / e.total);
      xhr.onload = () => { if (xhr.status >= 300) setError(`${f.name}: ${xhr.responseText}`); next(); };
      xhr.onerror = () => { setError(`${f.name}: upload failed`); next(); };
      setUpload(0);
      xhr.send(fd);
    };
    next();
  }

  async function addUrl() {
    setError(null);
    try {
      await api(`/api/campaigns/${campaignId}/sources/url`, { method: "POST", json: { url, approved_source: approved } });
      setUrl(""); reload();
    } catch (e) { setError(e instanceof Error ? e.message : String(e)); }
  }

  async function setApproval(s: Source, v: boolean) {
    await api(`/api/sources/${s.id}`, { method: "PATCH", json: { approved_source: v } });
    reload();
  }

  return (
    <div className="space-y-6">
      <ErrorBox error={error} />
      <Card title="Add source videos">
        <div className="grid gap-4 md:grid-cols-2">
          <Field label="Upload files" hint="MP4, MOV, MKV or WEBM. Large files are fine.">
            <input type="file" multiple accept="video/*" onChange={(e) => uploadFiles(e.target.files)}
              className="block w-full text-sm text-ink-300 file:mr-3 file:rounded-lg file:border-0 file:bg-ink-800 file:px-3 file:py-2 file:text-ink-100" />
            {upload !== null && <div className="mt-2"><Progress value={upload} /></div>}
          </Field>
          <Field label="Or a direct download link" hint="Google Drive, Dropbox, WeTransfer download links. Not YouTube/TikTok/Instagram.">
            <div className="flex gap-2">
              <input className={inputCls} value={url} onChange={(e) => setUrl(e.target.value)} placeholder="https://drive.google.com/…" />
              <Button onClick={addUrl} disabled={!url}>Add</Button>
            </div>
          </Field>
        </div>
        <label className="mt-4 flex items-start gap-3 rounded-xl bg-ink-850 p-3 text-sm">
          <input type="checkbox" className="mt-0.5" checked={approved} onChange={(e) => setApproved(e.target.checked)} />
          <span>I confirm these videos are source material <b>released for this campaign</b> (Clip Army terms, art. 7). Unconfirmed videos are stored but never processed.</span>
        </label>
      </Card>
      {!sources?.length ? <Empty title="No source videos yet" /> : (
        <Card>
          <Table head={["Video", "Length", "Resolution", "Status", "Campaign material", ""]}>
            {sources.map((s) => (
              <tr key={s.id}>
                <Td><Link href={`/videos/${s.id}`} className="text-ink-100 hover:text-accent">{s.title}</Link>
                  {s.error && <div className="mt-0.5 max-w-md truncate text-xs text-rose-300">{s.error}</div>}</Td>
                <Td className="tabular-nums text-ink-300">{fmtTime(s.duration)}</Td>
                <Td className="text-ink-400">{s.width ? `${s.width}×${s.height}` : "–"}</Td>
                <Td><Badge>{s.status}</Badge></Td>
                <Td>{s.approved_source ? <Badge tone="green">confirmed</Badge> :
                  <Button variant="ghost" onClick={() => setApproval(s, true)}>Confirm</Button>}</Td>
                <Td className="text-right">
                  {s.status === "failed" && <Button variant="ghost" onClick={async () => { await api(`/api/sources/${s.id}/reprocess?stage=ingest`, { method: "POST" }); reload(); }}>Retry</Button>}
                  <Button variant="ghost" onClick={async () => { if (confirm(`Delete ${s.title}? The file is removed from storage.`)) { await api(`/api/sources/${s.id}`, { method: "DELETE" }); reload(); } }}>Delete</Button>
                </Td>
              </tr>
            ))}
          </Table>
        </Card>
      )}
    </div>
  );
}
