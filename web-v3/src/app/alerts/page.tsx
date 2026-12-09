"use client";

import React, { useCallback, useEffect, useState } from "react";
import Link from "next/link";
import { AlertOctagon, CheckCircle2, MessageSquare, TrendingUp } from "lucide-react";
import { BPAlert, fmtDateTime, fmtDay, getAlerts, resolveAlert } from "@/lib/herald";
import { Badge, Button, Card, ClinicShell, Empty, ErrorNote } from "@/components/ui/kit";

export default function AlertsPage() {
  const [status, setStatus] = useState<"open" | "resolved">("open");
  const [alerts, setAlerts] = useState<BPAlert[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState<string | null>(null);
  const [focus, setFocus] = useState<string | null>(null);

  const load = useCallback(async () => {
    try {
      setAlerts((await getAlerts(status)).alerts);
      setError(null);
    } catch (e) {
      setError((e as Error).message);
    }
  }, [status]);

  useEffect(() => {
    setFocus(new URLSearchParams(window.location.search).get("patient"));
  }, []);
  useEffect(() => { load(); }, [load]);

  const resolve = async (id: string) => {
    setBusy(id);
    try { await resolveAlert(id); await load(); } catch (e) { setError((e as Error).message); } finally { setBusy(null); }
  };

  const urgent = alerts.filter((a) => a.kind === "urgent");
  const trends = alerts.filter((a) => a.kind === "trend");

  return (
    <ClinicShell
      title="Blood pressure alerts"
      subtitle="Very high readings page on-call staff right away. 14-day patterns go to care coordinators, with a daily reminder while they last."
      actions={
        <div className="flex rounded-lg border border-silver-200 bg-surface p-1 text-sm shadow-sm">
          {(["open", "resolved"] as const).map((s) => (
            <button key={s} type="button" onClick={() => setStatus(s)}
              className={`rounded-md px-3 py-1 font-medium capitalize ${status === s ? "bg-sapphire-700 text-white" : "text-slate-600 hover:text-slate-900"}`}>
              {s}
            </button>
          ))}
        </div>
      }
    >
      <ErrorNote message={error} />
      {alerts.length === 0 && !error && (
        <Empty title={status === "open" ? "No open blood pressure alerts" : "No resolved alerts yet"}
          body="New alerts appear here and in your notifications." />
      )}
      <div className="grid gap-6 lg:grid-cols-2">
        {urgent.length > 0 && (
          <div className="space-y-3">
            <h2 className="flex items-center gap-2 text-sm font-semibold uppercase tracking-wide text-rose-700">
              <AlertOctagon className="h-4 w-4" /> Very high readings ({urgent.length})
            </h2>
            {urgent.map((a) => (
              <AlertCard key={a.id} alert={a} highlighted={focus === a.patient_id} busy={busy === a.id} onResolve={resolve} status={status} />
            ))}
          </div>
        )}
        {trends.length > 0 && (
          <div className="space-y-3">
            <h2 className="flex items-center gap-2 text-sm font-semibold uppercase tracking-wide text-amber-700">
              <TrendingUp className="h-4 w-4" /> 14-day patterns ({trends.length})
            </h2>
            {trends.map((a) => (
              <AlertCard key={a.id} alert={a} highlighted={focus === a.patient_id} busy={busy === a.id} onResolve={resolve} status={status} />
            ))}
          </div>
        )}
      </div>
      <p className="mt-6 text-xs text-slate-500">
        Alerts summarize patient-reported and device readings for clinician review. They are not a diagnosis.
        Thresholds follow American Heart Association categories and can be changed for your clinic.
      </p>
    </ClinicShell>
  );
}

function AlertCard({ alert, highlighted, busy, onResolve, status }: {
  alert: BPAlert; highlighted: boolean; busy: boolean; onResolve: (id: string) => void; status: string;
}) {
  const d = alert.details;
  const urgent = alert.kind === "urgent";
  return (
    <Card className={`p-4 ${highlighted ? "ring-2 ring-sapphire-600" : ""} ${urgent ? "border-l-4 border-l-rose-500" : "border-l-4 border-l-amber-400"}`}>
      <div className="flex items-start justify-between gap-3">
        <div>
          <p className="text-base font-semibold text-slate-900">{alert.patient_name}</p>
          <p className="text-xs text-slate-500">Opened {fmtDateTime(alert.opened_at)}
            {alert.last_notified_on && !urgent ? ` · last reminder ${fmtDay(alert.last_notified_on)}` : ""}</p>
        </div>
        {urgent ? (
          <span className="rounded-lg bg-rose-600 px-2.5 py-1 text-lg font-semibold tabular-nums text-white">{d.systolic}/{d.diastolic}</span>
        ) : (
          <Badge tone="amber">14-day avg {Math.round(d.mean_systolic ?? 0)}/{Math.round(d.mean_diastolic ?? 0)}</Badge>
        )}
      </div>
      {urgent && d.measured_at && <p className="mt-2 text-sm text-slate-700">Measured {fmtDateTime(d.measured_at)}.</p>}
      {!urgent && (
        <ul className="mt-2 space-y-1 text-sm text-slate-700">
          {(d.reasons || []).map((r) => <li key={r} className="flex gap-2"><span className="mt-2 h-1 w-1 shrink-0 rounded-full bg-amber-500" />{r}</li>)}
          <li className="text-xs text-slate-500">{d.days_with_readings} days with readings, {d.first_day && fmtDay(d.first_day)} to {d.last_day && fmtDay(d.last_day)}.</li>
        </ul>
      )}
      <div className="mt-3 flex flex-wrap gap-2">
        <Link href={`/inbox?patient=${encodeURIComponent(alert.patient_id)}`}
          className="inline-flex items-center gap-1.5 rounded-lg border border-silver-200 bg-surface px-3 py-1.5 text-sm font-medium text-slate-700 shadow-sm hover:bg-silver-100">
          <MessageSquare className="h-4 w-4" /> Message patient
        </Link>
        {status === "open" && (
          <Button onClick={() => onResolve(alert.id)} disabled={busy} tone="secondary">
            <CheckCircle2 className="h-4 w-4" /> {busy ? "Resolving…" : "Mark reviewed"}
          </Button>
        )}
      </div>
    </Card>
  );
}
