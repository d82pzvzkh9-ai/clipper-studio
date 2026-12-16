"use client";

import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { Suspense, useState } from "react";
import { api, fmtDate, mediaUrl, useApi } from "@/lib/api";
import type { Account, Publication } from "@/lib/types";
import { Badge, Button, Card, Empty, ErrorBox, Notice, PageHeader, PLATFORM_LABEL, Table, Td } from "@/components/ui";

type PlatformStatus = { configured: boolean; setup: string; scopes: string[] };
type SettingsStatus = { platforms: Record<string, PlatformStatus> };

function OAuthBanner() {
  const q = useSearchParams();
  const connected = q.get("connected");
  const oauthError = q.get("oauth_error");
  if (connected) return <div className="mb-6"><Notice tone="green">{PLATFORM_LABEL[connected] ?? connected} account connected.</Notice></div>;
  if (oauthError) return <div className="mb-6"><Notice>Connecting failed: {oauthError}</Notice></div>;
  return null;
}

function Accounts() {
  const { data: settings } = useApi<SettingsStatus>("/api/settings");
  const { data: accounts, reload } = useApi<Account[]>("/api/accounts");
  const [err, setErr] = useState<string | null>(null);

  async function connect(platform: string) {
    setErr(null);
    try {
      const { url } = await api<{ url: string }>(`/api/oauth/${platform}/start`);
      window.location.assign(url);
    } catch (e) { setErr(e instanceof Error ? e.message : String(e)); }
  }
  async function disconnect(a: Account) {
    if (!window.confirm(`Disconnect ${a.display_name}? Stored tokens are deleted. You can reconnect later.`)) return;
    await api(`/api/accounts/${a.id}`, { method: "DELETE" });
    reload();
  }

  return (
    <div className="grid gap-4 lg:grid-cols-3">
      <ErrorBox error={err} />
      {Object.entries(PLATFORM_LABEL).map(([p, label]) => {
        const st = settings?.platforms?.[p];
        const accs = (accounts ?? []).filter((a) => a.platform === p);
        return (
          <Card key={p} title={label} actions={st && <Badge tone={st.configured ? "green" : "amber"}>{st.configured ? "app configured" : "app not configured"}</Badge>}>
            {st && !st.configured && <p className="mb-3 text-xs leading-relaxed text-ink-400">{st.setup}</p>}
            <div className="space-y-2">
              {accs.map((a) => (
                <div key={a.id} className="flex items-center justify-between gap-2 rounded-xl border border-ink-800 px-3 py-2 text-sm">
                  <div>
                    <div className="text-ink-100">{a.display_name}</div>
                    <div className="text-xs text-ink-500">{a.expires_at ? `token until ${fmtDate(a.expires_at)}` : "no expiry"}</div>
                  </div>
                  <div className="flex items-center gap-2"><Badge>{a.status}</Badge><Button variant="ghost" onClick={() => disconnect(a)}>Disconnect</Button></div>
                </div>
              ))}
              {!accs.length && <p className="text-sm text-ink-500">No account connected.</p>}
            </div>
            <Button className="mt-4 w-full" disabled={!st?.configured} onClick={() => connect(p)}>Connect {label}</Button>
          </Card>
        );
      })}
    </div>
  );
}

export default function PublishingPage() {
  const { data: pubs, error } = useApi<Publication[]>("/api/publications", { poll: 10000 });
  return (
    <>
      <PageHeader title="Publishing"
        subtitle="Uploads go through the official TikTok, Instagram and YouTube APIs. A post counts as published only after the platform confirms it." />
      <Suspense fallback={null}><OAuthBanner /></Suspense>
      <div className="mb-8"><Accounts /></div>
      <Card title="Publications">
        <ErrorBox error={error} />
        {!pubs?.length ? <Empty title="Nothing published or packaged yet">Open a ready clip and use its Publish tab.</Empty> : (
          <Table head={["Clip", "Platform", "Mode", "Status", "Link", "Created"]}>
            {pubs.map((p) => (
              <tr key={p.id}>
                <Td><Link className="text-ink-100 hover:text-accent" href={`/clips/${p.clip_id}`}>{p.clip_title ?? p.clip_id.slice(0, 8)}</Link></Td>
                <Td>{PLATFORM_LABEL[p.platform]}</Td>
                <Td className="text-ink-400">{p.mode}</Td>
                <Td><Badge>{p.status}</Badge>{p.error && <div className="mt-1 max-w-xs text-xs text-rose-300">{p.error}</div>}</Td>
                <Td>
                  {p.url && <a className="text-accent underline" href={p.url} target="_blank" rel="noreferrer">Post</a>}
                  {p.package_key && <a className="text-accent underline" href={mediaUrl(p.package_key)}>Zip</a>}
                </Td>
                <Td className="text-ink-500">{fmtDate(p.published_at ?? p.created_at)}</Td>
              </tr>
            ))}
          </Table>
        )}
      </Card>
    </>
  );
}
