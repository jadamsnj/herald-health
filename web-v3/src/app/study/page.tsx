"use client";

import React, { useEffect, useState } from "react";
import { getStudyMetrics, StudyMetrics } from "@/lib/herald";
import { Card, ClinicShell, ErrorNote, Stat } from "@/components/ui/kit";
import { ComparisonSection, PatientImportCard } from "@/components/StudyComparison";

const pct = (v: number | null) => (v == null ? "—" : `${v}%`);

/** The study endpoints, each with how many patients it counts and who is left out, so missing data never reads as success. */
export default function StudyPage() {
  const [m, setM] = useState<StudyMetrics | null>(null);
  const [error, setError] = useState<string | null>(null);
  useEffect(() => { getStudyMetrics().then(setM).catch((e) => setError((e as Error).message)); }, []);
  if (!m) return <ClinicShell title="Study"><ErrorNote message={error} /></ClinicShell>;
  const s = m.sbp_change_90d;
  return (
    <ClinicShell title="Study" subtitle={`${m.patients} enrolled patients · as of ${m.as_of}. Primary endpoint: change in home systolic BP at 90 days.`}>
      <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
        <Stat label="Home systolic change at 90 days (median)" value={s.median_mmhg == null ? "—" : `${s.median_mmhg > 0 ? "+" : ""}${s.median_mmhg} mmHg`}
          tone={s.median_mmhg != null && s.median_mmhg <= -5 ? "emerald" : undefined}
          hint={`${s.n} patients with days 1-7 and 84-90 · ${s.dropped_5_or_more} dropped 5+ · ${s.not_yet_90_days} not yet at 90 days · ${s.missing_readings} missing readings`} />
        <Stat label="Under goal now" value={pct(m.control_rate.pct)} hint={`${m.control_rate.n} patients with 3+ readings this week · ${m.control_rate.excluded_too_few_readings} left out for too few readings`} />
        <Stat label="Measured 16+ of 30 days" value={pct(m.adherence_16_of_30.pct)} hint={`${m.adherence_16_of_30.n} patients enrolled 30+ days`} />
        <Stat label="Follow-ups closed within 7 days" value={pct(m.followups_closed_7d.pct)} hint={`${m.followups_closed_7d.n} alert and agent follow-ups, last 90 days`} />
        <Stat label="Days to a treatment decision (median)" value={m.days_to_treatment_decision.median_days ?? "—"}
          hint={`From first above-goal flag to a change or documented reason · ${m.days_to_treatment_decision.n} decided · ${m.days_to_treatment_decision.still_open} still open`} />
        <Stat label="Staff minutes per patient, last 30 days" value={m.staff_minutes_per_patient_month.value ?? "—"} hint={m.staff_minutes_per_patient_month.note} />
      </div>
      <Card className="mt-4 p-4 text-sm text-slate-700">
        <h2 className="mb-1 font-semibold text-slate-900">Agent decisions</h2>
        <p>{m.agent.approved} approved ({m.agent.approved_unedited} without edits) · {m.agent.dismissed} dismissed. A high unedited rate means the drafts match how your clinicians work.</p>
      </Card>
      <ComparisonSection />
      <PatientImportCard />
    </ClinicShell>
  );
}
