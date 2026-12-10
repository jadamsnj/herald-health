"use client";

import React, { useCallback, useEffect, useState } from "react";
import Link from "next/link";
import { createLabFeed, fmtDateTime, getLabFeeds, labFeedAction, LabFeedItem } from "@/lib/herald";
import { Badge, Button, Card, Empty, ErrorNote } from "@/components/ui/kit";

const input = "rounded-lg border border-silver-200 bg-surface px-2.5 py-1.5 text-sm focus:border-sapphire-600 focus:outline-none";

/** Admin: direct results interfaces from Quest, Labcorp or another lab, for this clinic's account. */
export function LabFeedsAdmin() {
  const [data, setData] = useState<{ feeds: LabFeedItem[]; s3_bucket_configured: boolean } | null>(null);
  const [lab, setLab] = useState("quest");
  const [account, setAccount] = useState("");
  const [transport, setTransport] = useState("https");
  const [secret, setSecret] = useState<{ feed: string; token: string } | null>(null);
  const [error, setError] = useState<string | null>(null);
  const load = useCallback(() => getLabFeeds().then(setData).catch((e) => setError((e as Error).message)), []);
  useEffect(() => { load(); }, [load]);
  const act = async (fn: () => Promise<unknown>) => { try { await fn(); setError(null); load(); } catch (e) { setError((e as Error).message); } };
  return (
    <div className="space-y-4">
      <Card className="p-4 text-sm text-slate-700">
        <p><strong>Results straight from the lab.</strong> Quest and Labcorp send results as HL7 messages for your clinic&apos;s account. Herald files each
          result on the right patient by MRN, never by name, keeps the lab&apos;s reference range and flag, and holds anything it can&apos;t match in the
          {" "}<Link className="text-sapphire-700 underline" href="/lab-inbox">lab inbox</Link>. Your EHR&apos;s lab results stay on as a fallback and skip anything a feed already delivered.</p>
        <p className="mt-2 text-xs text-slate-500">To start a feed, ask your Quest or Labcorp representative for a results interface (HL7 v2.5.1 ORU^R01) to Herald.
          HTTPS feeds post to the address below with the token. File drops (SFTP) land in Herald&apos;s secure S3 bucket{data && !data.s3_bucket_configured ? ", which the Herald team sets up for your clinic" : ""}.</p>
      </Card>
      <ErrorNote message={error} />
      {secret && (
        <Card className="border-amber-200 bg-amber-50 p-4 text-sm">
          <p className="font-medium text-amber-900">Copy this token now. Herald shows it only once.</p>
          <code className="mt-1 block break-all rounded bg-white px-2 py-1">{secret.token}</code>
          <Button tone="secondary" className="mt-2" onClick={() => setSecret(null)}>Done</Button>
        </Card>
      )}
      {data && data.feeds.length === 0 && <Empty title="No lab feeds yet" body="Add one for each lab account your clinic orders through." />}
      {data?.feeds.map((f) => (
        <Card key={f.id} className="flex flex-wrap items-center justify-between gap-3 p-4 text-sm">
          <div>
            <p className="font-semibold text-slate-900">{f.label} {f.account_number && <span className="font-normal text-slate-500">· account {f.account_number}</span>}
              {" "}<Badge tone={f.status === "active" ? "emerald" : "slate"}>{f.status}</Badge></p>
            <p className="text-xs text-slate-500">{f.transport === "https" ? <>HTTPS: <code>{f.endpoint}</code></> : <>File drop: <code>{f.s3_prefix}/incoming/</code></>}
              {" "}· {f.last_received_at ? `last result ${fmtDateTime(f.last_received_at)}` : "nothing received yet"}</p>
            {f.last_error && <p className="text-xs text-rose-700">Last problem: {f.last_error}</p>}
          </div>
          <div className="flex gap-2">
            {f.transport === "https" && <Button tone="secondary" onClick={() => act(async () => { const r = await labFeedAction(f.id, "rotate-token"); if (r.token) setSecret({ feed: f.id, token: r.token }); })}>New token</Button>}
            <Button tone="secondary" onClick={() => act(() => labFeedAction(f.id, f.status === "active" ? "pause" : "resume"))}>{f.status === "active" ? "Pause" : "Resume"}</Button>
          </div>
        </Card>
      ))}
      <Card className="flex flex-wrap items-end gap-2 p-4 text-sm">
        <label className="flex flex-col gap-1">Lab<select className={input} value={lab} onChange={(e) => setLab(e.target.value)}>
          <option value="quest">Quest Diagnostics</option><option value="labcorp">Labcorp</option><option value="other">Another lab</option></select></label>
        <label className="flex flex-col gap-1">Clinic account number<input className={input} value={account} onChange={(e) => setAccount(e.target.value)} placeholder="Optional" /></label>
        <label className="flex flex-col gap-1">How results arrive<select className={input} value={transport} onChange={(e) => setTransport(e.target.value)}>
          <option value="https">HTTPS from an interface engine</option><option value="s3">File drop (SFTP)</option></select></label>
        <Button onClick={() => act(async () => { const r = await createLabFeed({ lab, account_number: account || undefined, transport }); if (r.token) setSecret({ feed: r.id, token: r.token }); setAccount(""); })}>Add lab feed</Button>
      </Card>
    </div>
  );
}
