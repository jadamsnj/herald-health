"use client";

import React, { useEffect, useState } from "react";
import Link from "next/link";
import { FileUp } from "lucide-react";
import { ComparisonGroup, getComparison, getComparisonPatients, importPatients, patientHref, PatientImportResult } from "@/lib/herald";
import { Badge, Button, Card, ErrorNote } from "@/components/ui/kit";

const input = "rounded-lg border border-silver-200 bg-surface px-2.5 py-1.5 text-sm focus:border-sapphire-600 focus:outline-none";
const LABEL = { enrolled: "Enrolled in Herald", comparison: "Comparison group (not enrolled)" } as const;
const signed = (v: number | null) => (v == null ? "—" : `${v > 0 ? "+" : ""}${v} mmHg`);

/** Enrolled patients against the clinic's own non-enrolled patients, measured the same way. */
export function ComparisonSection() {
  const [setting, setSetting] = useState<"office" | "home">("office");
  const [months, setMonths] = useState(3);
  const [data, setData] = useState<Awaited<ReturnType<typeof getComparison>> | null>(null);
  const [people, setPeople] = useState<{ patient_id: string; name: string; age: number }[]>([]);
  const [error, setError] = useState<string | null>(null);
  useEffect(() => { getComparison(setting, months).then(setData).catch((e) => setError((e as Error).message)); }, [setting, months]);
  useEffect(() => { getComparisonPatients().then((r) => setPeople(r.patients)).catch(() => {}); }, []);
  const months12 = data ? Array.from(new Set([...data.groups.enrolled.monthly_median_systolic, ...data.groups.comparison.monthly_median_systolic].map((m) => m.month))).sort() : [];
  const at = (g: ComparisonGroup, month: string) => g.monthly_median_systolic.find((m) => m.month === month)?.systolic;
  return (
    <Card className="mt-4 space-y-3 p-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h2 className="font-semibold text-slate-900">Enrolled vs comparison group</h2>
        <div className="flex gap-2">
          <select className={input} value={setting} onChange={(e) => setSetting(e.target.value as "office" | "home")} aria-label="Readings">
            <option value="office">Office readings</option><option value="home">Home readings</option>
          </select>
          <select className={input} value={months} onChange={(e) => setMonths(Number(e.target.value))} aria-label="Follow-up">
            <option value={3}>3+ months of follow-up</option><option value={6}>6+ months</option><option value={12}>12+ months</option>
          </select>
        </div>
      </div>
      <ErrorNote message={error} />
      {data && (
        <>
          <div className="grid gap-3 md:grid-cols-2">
            {(["enrolled", "comparison"] as const).map((k) => {
              const g = data.groups[k];
              return (
                <div key={k} className="rounded-lg border border-silver-200 p-3 text-sm">
                  <p className="mb-1 font-medium text-slate-900">{LABEL[k]} <Badge>{g.patients} patients</Badge></p>
                  <p className="text-2xl font-semibold tabular-nums text-slate-900">{signed(g.systolic_change.median_mmhg)}</p>
                  <p className="text-xs text-slate-500">Median systolic change, first 30 days to latest 30 days · {g.systolic_change.n} patients ·
                    {" "}{g.systolic_change.dropped_5_or_more} dropped 5+ · {g.systolic_change.too_short} follow-up too short · {g.no_readings} no {setting} readings</p>
                  <p className="mt-2 text-slate-700">Under goal at latest reading: <strong>{g.under_goal_latest.pct == null ? "—" : `${g.under_goal_latest.pct}%`}</strong> of {g.under_goal_latest.n}</p>
                </div>
              );
            })}
          </div>
          {months12.length > 0 && (
            <div className="overflow-x-auto">
              <table className="w-full text-sm tabular-nums">
                <caption className="mb-1 text-left text-xs text-slate-500">Median daily systolic by month, last 12 months</caption>
                <thead><tr className="text-left text-xs text-slate-500"><th className="py-1 pr-3 font-medium">Group</th>
                  {months12.map((m) => <th key={m} className="px-2 py-1 font-medium">{new Date(m + "T12:00:00").toLocaleDateString(undefined, { month: "short", year: "2-digit" })}</th>)}</tr></thead>
                <tbody>
                  {(["enrolled", "comparison"] as const).map((k) => (
                    <tr key={k} className="border-t border-silver-100"><td className="py-1 pr-3 text-slate-700">{k === "enrolled" ? "Enrolled" : "Comparison"}</td>
                      {months12.map((m) => <td key={m} className="px-2 py-1 text-slate-900">{at(data.groups[k], m) ?? "—"}</td>)}</tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
          <p className="text-xs text-slate-500">{data.note}</p>
        </>
      )}
      {people.length > 0 && (
        <details className="text-sm">
          <summary className="cursor-pointer text-sapphire-700">Comparison patients ({people.length})</summary>
          <ul className="mt-2 grid gap-1 sm:grid-cols-2 lg:grid-cols-3">
            {people.map((p) => <li key={p.patient_id}><Link className="text-sapphire-700 hover:underline" href={patientHref(p.patient_id)}>{p.name}</Link> <span className="text-xs text-slate-500">{p.age}</span></li>)}
          </ul>
        </details>
      )}
    </Card>
  );
}

/** Admin: bring in existing patients and their history from a CSV or Excel export. Preview first. */
export function PatientImportCard() {
  const [file, setFile] = useState<File | null>(null);
  const [group, setGroup] = useState<"comparison" | "enrolled">("comparison");
  const [result, setResult] = useState<PatientImportResult | null>(null);
  const [error, setError] = useState<string | null>(null);
  const run = async (preview: boolean) => {
    if (!file) return;
    try { setResult(await importPatients(file, preview, group)); setError(null); } catch (e) { setError((e as Error).message); }
  };
  return (
    <Card className="mt-4 space-y-3 p-4 text-sm">
      <h2 className="font-semibold text-slate-900">Import existing patients and history</h2>
      <p className="text-slate-600">Upload an EHR export in any standard format: HL7 v2 results (ORU), FHIR R4 JSON, C-CDA (CCD) XML, or a spreadsheet (CSV or .xlsx).
        Herald reads patients, office BP, weight and tracked labs from each, and lists anything it didn&apos;t use. Spreadsheets need one row per visit or result, with columns:
        <code className="mx-1 rounded bg-canvas px-1">mrn</code> (required), <code className="rounded bg-canvas px-1">name</code> and
        <code className="mx-1 rounded bg-canvas px-1">age</code> for new patients, <code className="rounded bg-canvas px-1">group</code> (enrolled or comparison),
        <code className="mx-1 rounded bg-canvas px-1">date</code>, <code className="rounded bg-canvas px-1">systolic</code>/<code className="rounded bg-canvas px-1">diastolic</code> (office BP),
        <code className="mx-1 rounded bg-canvas px-1">weight</code>, and any of a1c, ldl, total_cholesterol, egfr, uacr, glucose.
        Patients are matched by MRN only. Comparison patients get no invites or alerts. Clinic admins only.</p>
      <div className="flex flex-wrap items-center gap-2">
        <label className="inline-flex cursor-pointer items-center gap-1.5 rounded-lg border border-silver-200 px-3 py-1.5 text-slate-700 hover:bg-silver-100">
          <FileUp className="h-4 w-4" /> {file ? file.name : "Choose file"}
          <input type="file" accept=".csv,.xlsx,.hl7,.txt,.json,.xml" className="sr-only"
            onChange={(e) => { setFile(e.target.files?.[0] || null); setResult(null); }} />
        </label>
        <select className={input} value={group} onChange={(e) => setGroup(e.target.value as "comparison" | "enrolled")} aria-label="Rows without a group">
          <option value="comparison">Rows without a group: comparison</option><option value="enrolled">Rows without a group: enrolled</option>
        </select>
        <Button tone="secondary" disabled={!file} onClick={() => run(true)}>Check file</Button>
        <Button disabled={!file || !result?.preview} onClick={() => run(false)}>Import</Button>
      </div>
      <ErrorNote message={error} />
      {result && (
        <div className="rounded-lg bg-canvas p-3">
          <p className="font-medium text-slate-900">{result.preview ? "Ready to import" : "Imported"}: {result.patients_new} new patients, {result.patients_matched} matched,
            {" "}{result.office_bp} office BP, {result.weight} weights, {result.labs} labs. {result.skipped_count ? `${result.skipped_count} rows skipped.` : ""}</p>
          <p className="text-xs text-slate-500">Read as {({ hl7v2: "HL7 v2", fhir: "FHIR", ccda: "C-CDA", csv: "CSV", xlsx: "Excel" } as Record<string, string>)[result.format] || result.format}.</p>
          {result.assessments > 0 && <p className="text-xs text-slate-600">{result.assessments} questionnaire scores filed.</p>}
          {result.notes.length > 0 && <ul className="mt-1 text-xs text-slate-600">{result.notes.map((n) => <li key={n}>{n}</li>)}</ul>}
          {result.skipped.length > 0 && (
            <ul className="mt-1 max-h-40 overflow-y-auto text-xs text-slate-600">
              {result.skipped.map((s) => <li key={s.row}>Row {s.row}: {s.reason}</li>)}
            </ul>
          )}
        </div>
      )}
    </Card>
  );
}
