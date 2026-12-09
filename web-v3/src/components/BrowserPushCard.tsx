"use client";

import React, { useEffect, useState } from "react";
import { BellRing, BellOff, Send } from "lucide-react";
import {
  browserPushActive, disableBrowserPush, enableBrowserPush, getPushStatus, PushStatus, pushSupported, sendTestPush,
} from "@/lib/herald";
import { Button, Card, ErrorNote } from "@/components/ui/kit";

/** Turns on browser push for this device: the 7 AM worklist, BP alerts and patient messages arrive with the tab closed. */
export function BrowserPushCard() {
  const [status, setStatus] = useState<PushStatus | null>(null);
  const [active, setActive] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [note, setNote] = useState<string | null>(null);

  const refresh = async () => {
    try {
      setStatus(await getPushStatus());
      setActive(await browserPushActive());
    } catch (e) { setError((e as Error).message); }
  };
  useEffect(() => { refresh(); }, []);

  const run = async (action: () => Promise<string | void>) => {
    setBusy(true); setError(null); setNote(null);
    try { const message = await action(); if (message) setNote(message); await refresh(); }
    catch (e) { setError((e as Error).message); }
    finally { setBusy(false); }
  };

  return (
    <Card className="max-w-2xl space-y-4 p-6">
      <div>
        <h2 className="text-sm font-semibold text-slate-900">Browser notifications</h2>
        <p className="mt-1 text-xs text-slate-500">
          Get the worklist, very high readings and patient messages on this computer or phone, even with Herald closed.
          Notifications say what happened, never who; open them to see details after sign-in.
        </p>
      </div>
      <ErrorNote message={error} />
      {status && !status.enabled && (
        <p className="text-sm text-slate-600">Browser notifications aren&apos;t set up for this clinic yet. Ask your Herald administrator.</p>
      )}
      {status?.enabled && !pushSupported() && (
        <p className="text-sm text-slate-600">This browser can&apos;t show notifications. On iPhone, add Herald to the Home Screen and open it from there.</p>
      )}
      {status?.enabled && pushSupported() && (
        <div className="flex flex-wrap items-center gap-3">
          {active ? (
            <>
              <Button tone="secondary" disabled={busy} onClick={() => run(async () => { await disableBrowserPush(); return "Notifications turned off on this device."; })}>
                <BellOff className="h-4 w-4" /> Turn off on this device
              </Button>
              <Button tone="ghost" disabled={busy} onClick={() => run(async () => { const r = await sendTestPush(); return r.sent ? "Test sent. It should appear in a few seconds." : "The test could not be delivered."; })}>
                <Send className="h-4 w-4" /> Send a test
              </Button>
            </>
          ) : (
            <Button disabled={busy} onClick={() => run(async () => { await enableBrowserPush(status.public_key!); return "Notifications are on for this device."; })}>
              <BellRing className="h-4 w-4" /> Turn on for this device
            </Button>
          )}
          <span className="text-xs text-slate-500">{status.devices} device{status.devices === 1 ? "" : "s"} registered</span>
        </div>
      )}
      {note && <p className="text-sm text-emerald-700">{note}</p>}
    </Card>
  );
}
