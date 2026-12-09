"use client";

import React, { useCallback, useEffect, useRef, useState } from "react";
import Link from "next/link";
import { CalendarClock, ChevronDown, ChevronRight, MessageSquare, Upload, Watch } from "lucide-react";
import { fmtDay, fmtTime, getScheduleDay, importScheduleCsv, ScheduledVisit, todayIso } from "@/lib/herald";
import { Badge, bpTone, Button, Card, ClinicShell, Empty, ErrorNote, Stat, tierLabel, tierTone } from "@/components/ui/kit";

export default function SchedulePage() {
  const [day, setDay] = useState(todayIso());
  const [visits, setVisits] = useState<ScheduledVisit[]>([]);
  const [open, setOpen] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const file = useRef<HTMLInputElement>(null);

  const load = useCallback(async () => {
    try {
      const data = await getScheduleDay(day);
      setVisits(data.visits);
      setOpen((current) => current ?? data.visits[0]?.appointment_id ?? null);
      setError(null);
    } catch (e) { setError((e as Error).message); }
  }, [day]);
  useEffect(() => { load(); }, [load]);

  const upload = async (f: File | undefined) => {
    if (!f) return;
    try {
      const result = await importScheduleCsv(f);
      const unmatched = result.results.filter((r) => r.status === "unmatched_patient").length;
      const invalid = result.results.filter((r) => r.status === "invalid").length;
      setNotice(`${result.scheduled} visits imported${unmatched ? `, ${unmatched} need a patient link` : ""}${invalid ? `, ${invalid} rows invalid` : ""}.`);
      load();
    } catch (e) { setError((e as Error).message); }
    if (file.current) file.current.value = "";
  };

  return (
    <ClinicShell
      title="Schedule & visit prep"
      subtitle="Visits from your EHR, each with a brief that leads with home blood pressure."
      actions={<>
        <label className="flex items-center gap-2 rounded-lg border border-silver-200 bg-surface px-3 py-1.5 text-sm shadow-sm">
          <CalendarClock className="h-4 w-4 text-sapphire-700" />
          <input type="date" value={day} onChange={(e) => { setOpen(null); setDay(e.target.value); }} className="bg-transparent font-medium focus:outline-none" />
        </label>
        <input ref={file} type="file" accept=".csv,text/csv" className="hidden" onChange={(e) => upload(e.target.files?.[0])} />
        <Button tone="secondary" onClick={() => file.current?.click()}><Upload className="h-4 w-4" /> Import CSV</Button>
      </>}
    >
      <div className="space-y-3">
        <ErrorNote message={error} />
        {notice && <p className="rounded-lg border border-emerald-200 bg-emerald-50 px-3 py-2 text-sm text-emerald-800">{notice}</p>}
        {visits.length === 0 && !error && (
          <Empty title={`No visits on ${fmtDay(day)}`} body="Visits arrive from your EHR each morning, or import a CSV export." />
        )}
        {visits.map((v) => <VisitRow key={v.appointment_id} visit={v} expanded={open === v.appointment_id}
          onToggle={() => setOpen(open === v.appointment_id ? null : v.appointment_id)} />)}
      </div>
    </ClinicShell>
  );
}

function VisitRow({ visit, expanded, onToggle }: { visit: ScheduledVisit; expanded: boolean; onToggle: () => void }) {
  const p = visit.prep;
  const avg = p.blood_pressure.average_14d;
  const a7 = p.blood_pressure.average_7d;
  const since = p.blood_pressure.since_last_visit;
  return (
    <Card>
      <button type="button" onClick={onToggle} className="flex w-full items-center gap-4 px-4 py-3 text-left">
        <div className="w-20 shrink-0">
          <p className="text-base font-semibold tabular-nums text-slate-900">{fmtTime(visit.scheduled_start)}</p>
          <p className="text-xs text-slate-500">{visit.duration_minutes} min</p>
        </div>
        <div className="min-w-0 flex-1">
          <p className="truncate text-base font-semibold text-slate-900">{p.patient.full_name} <span className="font-normal text-slate-500">· {p.patient.age}</span></p>
          <p className="truncate text-xs text-slate-500">{visit.visit_type} · {visit.clinician_name}{visit.room_label ? ` · ${visit.room_label}` : ""}</p>
        </div>
        <div className="hidden items-center gap-2 sm:flex">
          {p.open_alerts.length > 0 && <Badge tone="rose">{p.open_alerts.length} open alert{p.open_alerts.length > 1 ? "s" : ""}</Badge>}
          <Badge tone={bpTone((a7 || avg)?.systolic, (a7 || avg)?.diastolic)}>{a7 ? `7-day BP ${a7.systolic}/${a7.diastolic}` : avg ? `14-day BP ${avg.systolic}/${avg.diastolic}` : "No home BP"}</Badge>
          <Badge tone={tierTone(p.triage?.tier)}>{tierLabel(p.triage?.tier)}</Badge>
        </div>
        {expanded ? <ChevronDown className="h-5 w-5 text-slate-400" /> : <ChevronRight className="h-5 w-5 text-slate-400" />}
      </button>
      {expanded && (
        <div className="border-t border-silver-200 px-4 py-4">
          <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
            <Stat label="Home BP, 7-day avg (goal <130/80)" value={a7 ? `${a7.systolic}/${a7.diastolic}` : "No readings"}
              hint={a7 ? `${a7.days} of 7 days${since?.systolic_change != null ? ` · ${since.systolic_change > 0 ? "+" : ""}${since.systolic_change} systolic since ${fmtDay(since.last_visit)} visit` : ""}` : `14-day: ${avg ? `${avg.systolic}/${avg.diastolic}` : "none"}`}
              tone={a7 ? bpTone(a7.systolic, a7.diastolic) : "amber"} />
            <Stat label="Latest BP" value={p.blood_pressure.latest ? `${p.blood_pressure.latest.systolic}/${p.blood_pressure.latest.diastolic}` : "—"}
              hint={p.blood_pressure.latest ? `${fmtDay(p.blood_pressure.latest.measured_at)}${p.blood_pressure.latest.source ? ` · ${p.blood_pressure.latest.source}` : ""}` : "No reading"}
              tone={bpTone(p.blood_pressure.latest?.systolic, p.blood_pressure.latest?.diastolic)} />
            <Stat label="Open follow-ups" value={(p.open_followups || []).length || "None"} tone={(p.open_followups || []).length ? "amber" : undefined}
              hint={(p.open_followups || [])[0]?.title} />
            <Stat label="Weight" value={p.weight.latest ? `${p.weight.latest.weight} ${p.weight.latest.unit}` : "—"}
              hint={p.weight.latest ? fmtDay(p.weight.latest.measured_at) : "No reading"} />
          </div>
          <div className="mt-4 grid gap-4 lg:grid-cols-3">
            <div className="lg:col-span-2">
              <h3 className="text-xs font-semibold uppercase tracking-wide text-slate-500">Talking points</h3>
              {p.talking_points.length === 0 ? <p className="mt-1 text-sm text-slate-600">Nothing flagged for this visit.</p> : (
                <ul className="mt-1 space-y-1.5">
                  {p.talking_points.map((t) => <li key={t} className="flex gap-2 text-sm text-slate-800"><span className="mt-2 h-1.5 w-1.5 shrink-0 rounded-full bg-sapphire-600" />{t}</li>)}
                </ul>
              )}
              {p.agent && (
                <div className="mt-3 rounded-lg border border-sapphire-100 bg-sapphire-50/60 p-3 text-sm">
                  <p className="text-xs font-semibold uppercase tracking-wide text-sapphire-800">Next step from your protocol {p.agent.status === "pending" ? "(not yet decided)" : "(approved)"}</p>
                  <p className="text-slate-900">{p.agent.next_step}</p>
                  {p.agent.options.length > 0 && <p className="text-slate-600">Options: {p.agent.options.join("; ")}</p>}
                  <Link href={`/patient?id=${encodeURIComponent(p.patient.patient_id)}&tab=next`} className="text-xs font-medium text-sapphire-700 underline">Open the full reasoning and draft</Link>
                </div>
              )}
              {p.triage && <p className="mt-3 text-sm text-slate-600"><span className="font-medium text-slate-800">Wearable trend:</span> {p.triage.headline}</p>}
              {p.latest_checkin?.note && <p className="mt-2 text-sm text-slate-600"><span className="font-medium text-slate-800">Patient note ({fmtDay(p.latest_checkin.date)}):</span> {p.latest_checkin.note}</p>}
            </div>
            <div>
              <h3 className="text-xs font-semibold uppercase tracking-wide text-slate-500">Devices</h3>
              {p.wearable.sources.length === 0 ? <p className="mt-1 text-sm text-slate-600">No connected device.</p> : (
                <ul className="mt-1 space-y-1">
                  {p.wearable.sources.map((s) => (
                    <li key={s.provider} className="flex items-center gap-2 text-sm text-slate-700">
                      <Watch className="h-4 w-4 text-slate-400" /> {s.provider.replace("ow:", "")}
                      <span className="text-xs text-slate-500">{s.status}{s.latest_day ? ` · ${fmtDay(s.latest_day)}` : ""}</span>
                    </li>
                  ))}
                </ul>
              )}
              <Link href={`/inbox?patient=${encodeURIComponent(p.patient.patient_id)}`}
                className="mt-3 inline-flex items-center gap-1.5 text-sm font-medium text-sapphire-700 hover:underline">
                <MessageSquare className="h-4 w-4" /> Messages and notes
              </Link>
            </div>
          </div>
          <p className="mt-4 text-[11px] text-slate-400">{p.disclaimer}</p>
        </div>
      )}
    </Card>
  );
}
