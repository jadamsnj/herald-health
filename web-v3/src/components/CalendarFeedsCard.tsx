"use client";

import React, { useEffect, useState } from "react";
import { CalendarPlus, RefreshCw, Trash2 } from "lucide-react";
import { addCalendarFeed, CalendarFeed, CalendarSync, fmtDateTime, getCalendarFeeds, removeCalendarFeed, syncCalendarFeed } from "@/lib/herald";
import { Badge, Button, Card, ErrorNote } from "@/components/ui/kit";

function summary(sync: CalendarSync) {
  const parts = [`${sync.scheduled} visit${sync.scheduled === 1 ? "" : "s"} added for today and tomorrow`];
  if (sync.skipped_no_mrn) parts.push(`${sync.skipped_no_mrn} event${sync.skipped_no_mrn === 1 ? "" : "s"} without an MRN skipped`);
  if (sync.unmatched_mrns.length) parts.push(`MRN not linked to a patient: ${sync.unmatched_mrns.join(", ")}`);
  return parts.join(". ") + ".";
}

/** Connects a clinician's Google or Outlook calendar so the visit prep brief follows their real schedule. */
export function CalendarFeedsCard() {
  const [feeds, setFeeds] = useState<CalendarFeed[]>([]);
  const [hint, setHint] = useState("");
  const [url, setUrl] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [note, setNote] = useState<string | null>(null);

  const load = () => getCalendarFeeds().then((r) => { setFeeds(r.calendars); setHint(r.mrn_hint); }).catch((e) => setError((e as Error).message));
  useEffect(() => { load(); }, []);

  const run = async (action: () => Promise<string>) => {
    setBusy(true); setError(null); setNote(null);
    try { setNote(await action()); await load(); } catch (e) { setError((e as Error).message); } finally { setBusy(false); }
  };

  return (
    <Card className="max-w-2xl space-y-4 p-6">
      <div>
        <h2 className="text-sm font-semibold text-slate-900">Your calendar</h2>
        <p className="mt-1 text-xs text-slate-500">
          If your visits live in Google Calendar or Outlook rather than the EHR, paste the calendar&apos;s private iCal address.
          Google: Settings → your calendar → Integrate calendar → Secret address in iCal format.
          Outlook: Settings → Calendar → Shared calendars → Publish a calendar → ICS link. {hint}
        </p>
      </div>
      <ErrorNote message={error} />
      {feeds.map((f) => (
        <div key={f.id} className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-silver-200 p-3">
          <div className="min-w-0">
            <p className="text-sm font-medium text-slate-900">{f.label} <span className="text-xs font-normal text-slate-500">{f.address}</span></p>
            <p className="text-xs text-slate-500">
              {f.last_synced_at ? `Last read ${fmtDateTime(f.last_synced_at)}` : "Not read yet"}
              {f.last_result.status === "failed" && <> · <Badge tone="rose">{f.last_result.detail || "Failed"}</Badge></>}
            </p>
          </div>
          <div className="flex gap-1">
            <Button tone="ghost" disabled={busy} onClick={() => run(async () => summary((await syncCalendarFeed(f.id)).sync))}><RefreshCw className="h-4 w-4" /> Read now</Button>
            <Button tone="ghost" disabled={busy} onClick={() => run(async () => { await removeCalendarFeed(f.id); return "Calendar disconnected. Visits already on the schedule stay."; })}><Trash2 className="h-4 w-4" /> Remove</Button>
          </div>
        </div>
      ))}
      <div className="flex flex-wrap gap-2">
        <input type="url" value={url} onChange={(e) => setUrl(e.target.value)} placeholder="https://calendar.google.com/calendar/ical/…/basic.ics"
          className="min-w-[260px] flex-1 rounded-lg border border-silver-200 px-3 py-2 text-sm focus:border-sapphire-600 focus:outline-none" />
        <Button disabled={busy || url.length < 12} onClick={() => run(async () => { const r = await addCalendarFeed(url.trim()); setUrl(""); return summary(r.sync); })}>
          <CalendarPlus className="h-4 w-4" /> Connect calendar
        </Button>
      </div>
      {note && <p className="text-sm text-emerald-700">{note}</p>}
      <p className="text-xs text-slate-500">The address is stored encrypted and never shown again. Events become visits only when they include the patient&apos;s MRN; nothing is matched by name.</p>
    </Card>
  );
}
