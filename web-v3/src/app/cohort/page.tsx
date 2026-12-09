"use client";

import React, { useCallback, useEffect, useState } from "react";
import Link from "next/link";
import { CohortDashboard, CohortRow, getCohortDashboard, getStaffDirectory, getTags, fmtDay, patientHref } from "@/lib/herald";
import { Badge, Card, ClinicShell, Empty, ErrorNote, Stat } from "@/components/ui/kit";

const input = "rounded-lg border border-silver-200 bg-surface px-2.5 py-1.5 text-sm focus:border-sapphire-600 focus:outline-none";
// BP categories are ordered by severity: one hue, light to dark. "No readings" is neutral gray, never part of the scale.
const BAND_FILL = ["#BFDBFE", "#93C5FD", "#3B82F6", "#1E3A8A", "#CBD5E1"];
const pct = (v: number | null | undefined) => (v == null ? "—" : `${v}%`);

/** Panel-level view of the preventive metrics: how many patients are under their BP goal, and what drives it. */
export default function CohortPage() {
  const [data, setData] = useState<CohortDashboard | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [tags, setTags] = useState<string[]>([]);
  const [staff, setStaff] = useState<{ clinician_id: string; name: string }[]>([]);
  const [tag, setTag] = useState("");
  const [clinician, setClinician] = useState("");
  const [age, setAge] = useState("");
  const [view, setView] = useState<"above" | "quiet">("above");

  useEffect(() => {
    getTags().then((r) => setTags(r.tags.map((t) => t.tag))).catch(() => undefined);
    getStaffDirectory().then((r) => setStaff(r.staff)).catch(() => undefined);
  }, []);
  const load = useCallback(async () => {
    const [lo, hi] = age ? age.split("-").map(Number) : [undefined, undefined];
    try { setData(await getCohortDashboard({ tag: tag || undefined, clinician: clinician || undefined, age_min: lo, age_max: hi })); setError(null); }
    catch (e) { setError((e as Error).message); }
  }, [tag, clinician, age]);
  useEffect(() => { load(); }, [load]);

  const filters = (
    <>
      <select className={input} value={tag} onChange={(e) => setTag(e.target.value)} aria-label="Tag">
        <option value="">All patients</option>{tags.map((t) => <option key={t} value={t}>{t}</option>)}
      </select>
      <select className={input} value={clinician} onChange={(e) => setClinician(e.target.value)} aria-label="Clinician">
        <option value="">All clinicians</option>{staff.map((s) => <option key={s.clinician_id} value={s.clinician_id}>{s.name}</option>)}
      </select>
      <select className={input} value={age} onChange={(e) => setAge(e.target.value)} aria-label="Age">
        <option value="">All ages</option><option value="18-44">18–44</option><option value="45-64">45–64</option><option value="65-74">65–74</option><option value="75-120">75 and over</option>
      </select>
    </>
  );

  if (!data) return <ClinicShell title="Cohorts" actions={filters}><ErrorNote message={error} /></ClinicShell>;
  const bp = data.bp;
  const list = view === "above" ? data.above_goal : data.no_recent_readings;

  return (
    <ClinicShell title="Cohorts" subtitle={`${data.patients} patients · through ${fmtDay(data.through)} · each patient is measured against their own BP goal`} actions={filters}>
      <ErrorNote message={error} />
      {data.patients === 0 ? <Empty title="No patients match these filters" /> : (
        <div className="space-y-4">
          <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
            <Card className="p-4">
              <p className="text-xs font-medium uppercase tracking-wide text-slate-500">Under BP goal, last 7 days</p>
              <p className="mt-1 text-4xl font-semibold tabular-nums text-slate-900">{pct(bp.at_goal_pct)}</p>
              <p className="text-sm text-slate-600">{bp.at_goal} of {bp.patients_with_readings_7d} patients with readings</p>
              {bp.no_readings_7d > 0 && <p className="text-sm text-amber-800">{bp.no_readings_7d} with no readings are not counted as at goal</p>}
            </Card>
            <Stat label="BP trending up (21 days)" value={bp.trending_up} hint="Rising 2+ mmHg a week" tone={bp.trending_up ? "amber" : undefined} />
            <Stat label={`Measuring ${data.adherence.threshold_days}+ days of 30`} value={pct(data.adherence.adherent_pct)}
              hint={`${data.adherence.adherent} patients · median ${data.adherence.median_reading_days_30 ?? "—"} days`} />
            <Stat label="Follow-ups overdue" value={data.follow_up.patients_overdue} tone={data.follow_up.patients_overdue ? "rose" : undefined}
              hint={`${data.follow_up.tasks_overdue} tasks · ${data.follow_up.patients_with_open_alerts} patients with open alerts`} />
          </div>

          <div className="grid gap-4 lg:grid-cols-2">
            <Card className="p-4">
              <h2 className="text-sm font-semibold text-slate-900">BP categories (7-day home average)</h2>
              <ul className="mt-3 space-y-2">
                {bp.bands.map((b, i) => (
                  <li key={b.band} className="grid grid-cols-[minmax(0,1fr)_2fr_auto] items-center gap-3 text-sm" title={`${b.band}: ${b.patients} patients (${pct(b.pct)})`}>
                    <span className="text-slate-700">{b.band}</span>
                    <span className="h-3 rounded-r bg-silver-100"><span className="block h-3 rounded-r" style={{ width: `${b.pct ?? 0}%`, background: BAND_FILL[i] }} /></span>
                    <span className="w-20 text-right tabular-nums text-slate-900">{b.patients} · {pct(b.pct)}</span>
                  </li>
                ))}
              </ul>
            </Card>
            <Card className="p-4">
              <h2 className="text-sm font-semibold text-slate-900">Share under BP goal, last 8 weeks</h2>
              <WeeklyLine weeks={bp.weekly_at_goal} />
            </Card>
          </div>

          <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
            <Stat label="Wearable synced, 7 days" value={pct(data.wearables.synced_7d_pct)} hint={`${data.wearables.synced_7d} patients`} />
            <Stat label={`Steps ${data.wearables.steps_target.toLocaleString()}+ a day`} value={pct(data.wearables.meeting_steps_target_pct)}
              hint={`${data.wearables.meeting_steps_target} of ${data.wearables.patients_with_steps} with step data`} />
            <Stat label="Questionnaires done, 90 days" value={pct(data.assessments.completion_pct)}
              hint={`${data.assessments.completed_90d} of ${data.assessments.sent_90d} sent · ${data.assessments.overdue} overdue`} />
            <Stat label="CGM time in range 70%+" value={pct(data.glucose.tir_at_least_70_pct)}
              hint={data.glucose.patients_with_cgm ? `${data.glucose.tir_at_least_70} of ${data.glucose.patients_with_cgm} with a CGM` : "No CGM data"} />
          </div>

          <div className="grid gap-4 lg:grid-cols-2">
            <Card className="overflow-hidden">
              <h2 className="border-b border-silver-200 px-4 py-3 text-sm font-semibold text-slate-900">Labs, latest in 12 months</h2>
              <table className="w-full text-sm">
                <thead className="bg-canvas text-left text-xs uppercase tracking-wide text-slate-500"><tr><th className="px-4 py-2">Test</th><th className="px-4 py-2">In range</th><th className="px-4 py-2">Out of range</th><th className="px-4 py-2">Not tested</th></tr></thead>
                <tbody className="divide-y divide-silver-100 tabular-nums">
                  {data.labs.map((l) => (
                    <tr key={l.code}><td className="px-4 py-2 text-slate-900">{l.name}</td><td className="px-4 py-2">{l.in_range} ({pct(l.in_range_pct)})</td>
                      <td className="px-4 py-2">{l.out_of_range}</td><td className="px-4 py-2 text-slate-500">{l.not_tested_12m}</td></tr>
                  ))}
                </tbody>
              </table>
            </Card>
            <Card className="overflow-hidden">
              <h2 className="border-b border-silver-200 px-4 py-3 text-sm font-semibold text-slate-900">PHQ-9, latest score ({data.assessments.phq9_patients} patients)</h2>
              {data.assessments.phq9_patients === 0 ? <p className="px-4 py-6 text-sm text-slate-500">No PHQ-9 results yet. Send one from a patient's chart or import past results.</p> : (
                <table className="w-full text-sm"><tbody className="divide-y divide-silver-100 tabular-nums">
                  {data.assessments.phq9_bands.map((b) => <tr key={b.band}><td className="px-4 py-2 text-slate-900">{b.band}</td><td className="px-4 py-2 text-right">{b.patients}</td></tr>)}
                </tbody></table>
              )}
            </Card>
          </div>

          <Card className="overflow-hidden">
            <div className="flex flex-wrap items-center gap-1 border-b border-silver-200 px-3 py-2">
              {([["above", `Above goal (${data.above_goal.length})`], ["quiet", `No readings 7+ days (${data.no_recent_readings.length})`]] as const).map(([id, label]) => (
                <button key={id} type="button" onClick={() => setView(id)} aria-pressed={view === id}
                  className={`rounded-md px-3 py-1.5 text-sm ${view === id ? "bg-sapphire-50 font-medium text-sapphire-800" : "text-slate-600"}`}>{label}</button>
              ))}
            </div>
            {list.length === 0 ? <p className="px-4 py-6 text-sm text-slate-500">Nobody here right now.</p> : <PatientTable rows={list} />}
          </Card>
        </div>
      )}
    </ClinicShell>
  );
}

function PatientTable({ rows }: { rows: CohortRow[] }) {
  return (
    <table className="w-full text-sm">
      <thead className="bg-canvas text-left text-xs uppercase tracking-wide text-slate-500">
        <tr><th className="px-4 py-2">Patient</th><th className="px-4 py-2">7-day BP</th><th className="px-4 py-2">Goal</th><th className="px-4 py-2">Reading days (30)</th><th className="px-4 py-2">Overdue</th><th className="px-4 py-2">Next step</th></tr>
      </thead>
      <tbody className="divide-y divide-silver-100 tabular-nums">
        {rows.map((r) => (
          <tr key={r.patient_id}>
            <td className="px-4 py-2"><Link className="font-medium text-sapphire-700 hover:underline" href={patientHref(r.patient_id)}>{r.name}</Link> <span className="text-slate-500">· {r.age}</span></td>
            <td className="px-4 py-2">{r.bp_7d ? `${r.bp_7d.systolic}/${r.bp_7d.diastolic ?? "—"}` : <span className="text-amber-800">{r.days_since_reading == null ? "Never measured" : `None for ${r.days_since_reading} days`}</span>}</td>
            <td className="px-4 py-2 text-slate-600">{r.goal.systolic}/{r.goal.diastolic}</td>
            <td className="px-4 py-2">{r.reading_days_30}</td>
            <td className="px-4 py-2">{r.followups_overdue ? <Badge tone="rose">{r.followups_overdue}</Badge> : "—"}</td>
            <td className="px-4 py-2"><Link className="text-sapphire-700 hover:underline" href={r.next_step === "Send reminder" ? `/inbox?patient=${encodeURIComponent(r.patient_id)}` : patientHref(r.patient_id)}>{r.next_step}</Link></td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}

/** One series, one axis (0–100%). Weeks without readings leave a gap rather than a zero. */
function WeeklyLine({ weeks }: { weeks: CohortDashboard["bp"]["weekly_at_goal"] }) {
  const [hover, setHover] = useState<number | null>(null);
  const W = 520, H = 180, L = 36, R = 12, T = 12, B = 28;
  const x = (i: number) => L + (i / Math.max(weeks.length - 1, 1)) * (W - L - R);
  const y = (v: number) => T + (1 - v / 100) * (H - T - B);
  const segments: string[] = [];
  let current = "";
  weeks.forEach((w, i) => {
    if (w.at_goal_pct == null) { if (current) segments.push(current); current = ""; return; }
    current += `${current ? "L" : "M"}${x(i).toFixed(1)},${y(w.at_goal_pct).toFixed(1)}`;
  });
  if (current) segments.push(current);
  const h = hover != null ? weeks[hover] : null;
  return (
    <div className="relative mt-2">
      <svg viewBox={`0 0 ${W} ${H}`} className="w-full" role="img" aria-label="Weekly share of patients under their BP goal"
        onMouseLeave={() => setHover(null)}>
        {[0, 50, 100].map((v) => (
          <g key={v}><line x1={L} x2={W - R} y1={y(v)} y2={y(v)} stroke="#E2E8F0" strokeWidth={1} />
            <text x={L - 6} y={y(v) + 4} textAnchor="end" fontSize={11} fill="#64748B">{v}%</text></g>
        ))}
        {segments.map((d) => <path key={d} d={d} fill="none" stroke="#1D4ED8" strokeWidth={2} strokeLinejoin="round" />)}
        {weeks.map((w, i) => (
          <g key={w.week_ending}>
            {w.at_goal_pct != null && <circle cx={x(i)} cy={y(w.at_goal_pct)} r={4} fill="#1D4ED8" stroke="#fff" strokeWidth={2} />}
            {i % 2 === weeks.length % 2 && <text x={x(i)} y={H - 8} textAnchor="middle" fontSize={11} fill="#64748B">{fmtDay(w.week_ending)}</text>}
            <rect x={x(i) - 20} y={T} width={40} height={H - T - B} fill="transparent" onMouseEnter={() => setHover(i)} onFocus={() => setHover(i)} tabIndex={0}
              aria-label={`Week ending ${fmtDay(w.week_ending)}: ${w.at_goal_pct == null ? "no readings" : `${w.at_goal_pct}% of ${w.patients_with_readings}`}`} />
          </g>
        ))}
        {hover != null && <line x1={x(hover)} x2={x(hover)} y1={T} y2={H - B} stroke="#94A3B8" strokeWidth={1} />}
      </svg>
      {h && (
        <div className="pointer-events-none absolute top-0 rounded-lg border border-silver-200 bg-surface px-3 py-2 text-xs shadow-clinical"
          style={{ left: `${(x(hover!) / W) * 100}%`, transform: "translateX(-50%)" }}>
          <p className="font-medium text-slate-900">Week ending {fmtDay(h.week_ending)}</p>
          <p className="text-slate-600">{h.at_goal_pct == null ? "No readings" : `${h.at_goal_pct}% under goal · ${h.patients_with_readings} patients measured`}</p>
        </div>
      )}
    </div>
  );
}
