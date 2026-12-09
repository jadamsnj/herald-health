"use client";

import React, { useCallback, useEffect, useState } from "react";
import Link from "next/link";
import { CheckCircle2, Circle, Clock, RefreshCw, XCircle } from "lucide-react";
import { DeviceCheck, fmtDateTime, getDeviceCheck, getRoster, patientHref, RosterRow, scoreNow } from "@/lib/herald";
import { Badge, Button, Card, ClinicShell, ErrorNote } from "@/components/ui/kit";

const input = "rounded-lg border border-silver-200 bg-surface px-2.5 py-1.5 text-sm focus:border-sapphire-600 focus:outline-none";
const SOURCES = [{ id: "apple", label: "Apple Watch" }, { id: "whoop", label: "WHOOP" }, { id: "cuff", label: "Bluetooth cuff" }];
const ICON = {
  pass: <CheckCircle2 className="h-5 w-5 text-emerald-600" aria-label="Done" />,
  waiting: <Clock className="h-5 w-5 text-amber-600" aria-label="Waiting" />,
  todo: <Circle className="h-5 w-5 text-slate-400" aria-label="Not started" />,
  fail: <XCircle className="h-5 w-5 text-rose-600" aria-label="Problem" />,
};

/** Real-device test: each step from invitation to the worklist, passing only when Herald holds the proof. Refreshes every 15 seconds. */
export default function DeviceTestPage() {
  const [patients, setPatients] = useState<RosterRow[]>([]);
  const [pid, setPid] = useState("");
  const [sources, setSources] = useState(["apple", "whoop", "cuff"]);
  const [check, setCheck] = useState<DeviceCheck | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  useEffect(() => {
    getRoster().then((r) => setPatients(r.patients)).catch((e) => setError((e as Error).message));
    const p = new URLSearchParams(window.location.search).get("patient"); if (p) setPid(p);
  }, []);
  const load = useCallback(() => {
    if (!pid || !sources.length) return;
    getDeviceCheck(pid, sources).then((c) => { setCheck(c); setError(null); }).catch((e) => setError((e as Error).message));
  }, [pid, sources]);
  useEffect(() => { load(); const t = setInterval(load, 15000); return () => clearInterval(t); }, [load]);
  return (
    <ClinicShell title="Real-device test" subtitle="Follow the test script on a real iPhone, Apple Watch, WHOOP and cuff. Each step turns green only when Herald has received the proof.">
      <Card className="mb-4 flex flex-wrap items-center gap-3 p-3 text-sm">
        <select className={input} value={pid} onChange={(e) => setPid(e.target.value)} aria-label="Test patient">
          <option value="">Choose the test patient</option>
          {patients.map((p) => <option key={p.patient_id} value={p.patient_id}>{p.name}</option>)}
        </select>
        {SOURCES.map((s) => (
          <label key={s.id} className="inline-flex items-center gap-1.5">
            <input type="checkbox" checked={sources.includes(s.id)} onChange={(e) => setSources(e.target.checked ? [...sources, s.id] : sources.filter((x) => x !== s.id))} /> {s.label}
          </label>
        ))}
        <Button tone="secondary" disabled={!pid} onClick={load}><RefreshCw className="h-4 w-4" /> Check again</Button>
        <Button tone="secondary" disabled={!pid || busy} onClick={async () => { setBusy(true); try { await scoreNow(pid); load(); } catch (e) { setError((e as Error).message); } finally { setBusy(false); } }}>Run scoring now</Button>
      </Card>
      <ErrorNote message={error} />
      {check && (
        <Card className="overflow-hidden">
          <div className="flex items-center justify-between border-b border-silver-200 px-4 py-3">
            <p className="font-semibold text-slate-900"><Link href={patientHref(check.patient_id)} className="hover:underline">{check.name}</Link></p>
            <div className="flex items-center gap-2 text-xs text-slate-500">
              <Badge tone={check.all_passed ? "emerald" : "amber"}>{check.passed} of {check.total} steps done</Badge> checked {fmtDateTime(check.checked_at)}
            </div>
          </div>
          <ol className="divide-y divide-silver-100">
            {check.steps.map((s, i) => (
              <li key={s.key} className="flex gap-3 px-4 py-3 text-sm">
                <span className="mt-0.5">{ICON[s.status]}</span>
                <div className="flex-1">
                  <p className="font-medium text-slate-900">{i + 1}. {s.label}</p>
                  <p className="text-slate-600">{s.detail}{s.at ? ` · ${fmtDateTime(s.at)}` : ""}</p>
                  {s.fix && s.status !== "pass" && <p className="mt-0.5 text-xs text-sapphire-800">Next: {s.fix}</p>}
                </div>
              </li>
            ))}
          </ol>
        </Card>
      )}
    </ClinicShell>
  );
}
