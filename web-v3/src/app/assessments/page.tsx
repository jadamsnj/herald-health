"use client";

import React, { useCallback, useEffect, useState } from "react";
import Link from "next/link";
import { AlertTriangle, CheckCircle2, FileUp } from "lucide-react";
import { AssessmentItem, fmtDay, getAssessmentQueue, importAssessments, ImportResult, patientHref, reviewAssessment } from "@/lib/herald";
import { Badge, Button, Card, ClinicShell, Empty, ErrorNote } from "@/components/ui/kit";

const FLAG_LABEL: Record<string, string> = { self_harm: "Self-harm answer", urgent_symptoms: "Urgent symptoms" };

/** Completed questionnaires waiting for a clinician's eyes, safety answers first; plus bulk import of past results. */
export default function AssessmentsPage() {
  const [items, setItems] = useState<AssessmentItem[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const load = useCallback(() => getAssessmentQueue().then((r) => { setItems(r.to_review); setError(null); }).catch((e) => setError((e as Error).message)), []);
  useEffect(() => { load(); }, [load]);
  return (
    <ClinicShell title="Assessments" subtitle="Questionnaires to review, safety answers first. Send or file one from a patient's chart.">
      <ErrorNote message={error} />
      <div className="grid gap-4 lg:grid-cols-[2fr_1fr]">
        <Card className="overflow-hidden">
          <h2 className="border-b border-silver-200 px-4 py-3 text-sm font-semibold text-slate-900">To review {items ? `(${items.length})` : ""}</h2>
          {!items ? null : items.length === 0 ? <div className="p-4"><Empty title="All caught up" body="New answers appear here as patients send them." /></div> : (
            <ul className="divide-y divide-silver-100">
              {items.map((a) => (
                <li key={a.id} className={`flex flex-wrap items-center justify-between gap-2 px-4 py-3 ${a.flags.length ? "bg-rose-50/60" : ""}`}>
                  <div>
                    <Link href={`${patientHref(a.patient_id)}&tab=assessments`} className="font-medium text-sapphire-700 hover:underline">{a.patient_name}</Link>
                    <p className="text-sm text-slate-600">{a.form_name} · {a.completed_at ? fmtDay(a.completed_at) : ""}</p>
                  </div>
                  <div className="flex flex-wrap items-center gap-2">
                    {a.flags.map((f) => <Badge key={f} tone="rose"><AlertTriangle className="h-3 w-3" /> {FLAG_LABEL[f] || f}</Badge>)}
                    {a.score != null && <Badge tone="sapphire">{a.score} · {a.band}</Badge>}
                    <Button tone="secondary" onClick={async () => { await reviewAssessment(a.id); load(); }}><CheckCircle2 className="h-4 w-4" /> Reviewed</Button>
                  </div>
                </li>
              ))}
            </ul>
          )}
        </Card>
        <ImportCard />
      </div>
    </ClinicShell>
  );
}

function ImportCard() {
  const [file, setFile] = useState<File | null>(null);
  const [result, setResult] = useState<ImportResult | null>(null);
  const [error, setError] = useState<string | null>(null);
  const run = async (preview: boolean) => {
    if (!file) return;
    try { setResult(await importAssessments(file, preview)); setError(null); } catch (e) { setError((e as Error).message); }
  };
  return (
    <Card className="space-y-3 p-4">
      <h2 className="text-sm font-semibold text-slate-900">Import past results</h2>
      <p className="text-sm text-slate-600">Bring in questionnaires your clinic already did (paper, EHR export). Save the spreadsheet as CSV with columns
        <code className="mx-1 rounded bg-canvas px-1">mrn</code> (or <code className="rounded bg-canvas px-1">patient_id</code>),
        <code className="mx-1 rounded bg-canvas px-1">form</code> (PHQ-9, GAD-7, PHQ-2, AUDIT-C),
        <code className="mx-1 rounded bg-canvas px-1">completed_on</code>, <code className="mx-1 rounded bg-canvas px-1">score</code>
        and optionally item answers (phq1–phq9, gad1–gad7) and a note. Patients are matched by MRN or Herald id, never by name.</p>
      <label className="inline-flex cursor-pointer items-center gap-1.5 text-sm font-medium text-sapphire-700">
        <FileUp className="h-4 w-4" /> {file ? file.name : "Choose CSV file"}
        <input type="file" accept=".csv,text/csv" className="hidden" onChange={(e) => { setFile(e.target.files?.[0] || null); setResult(null); }} />
      </label>
      <div className="flex gap-2">
        <Button tone="secondary" disabled={!file} onClick={() => run(true)}>Check file</Button>
        <Button disabled={!file || !result?.preview || !result.ready} onClick={() => run(false)}>Import {result?.preview && result.ready ? result.ready : ""} results</Button>
      </div>
      <ErrorNote message={error} />
      {result && (
        <div className="space-y-2 text-sm">
          <p className={result.preview ? "text-slate-700" : "font-medium text-emerald-700"}>
            {result.preview ? `${result.ready} rows ready to import. Nothing has been saved yet.` : `${result.imported} results imported and filed in each patient's record.`}
          </p>
          {result.skipped.length > 0 && (
            <div className="rounded-lg border border-amber-200 bg-amber-50 p-2">
              <p className="font-medium text-amber-900">{result.skipped.length} rows skipped</p>
              <ul className="mt-1 max-h-40 overflow-y-auto text-xs text-amber-900">{result.skipped.map((s) => <li key={s.row}>Row {s.row}: {s.reason}</li>)}</ul>
            </div>
          )}
        </div>
      )}
    </Card>
  );
}
