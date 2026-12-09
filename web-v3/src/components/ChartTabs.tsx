"use client";

import React, { useCallback, useEffect, useState } from "react";
import { AlertTriangle, CheckCircle2, FileUp, Paperclip, RefreshCw, Send } from "lucide-react";
import {
  addLab, assignAssessment, AssessmentFormInfo, AssessmentItem, attachAssessmentScan, cancelAssessment, confirmLab, discardLab,
  fmtDay, getAssessmentDetail, getAssessmentForms, getPatientAssessments, getPatientGlucose, getPatientLabs, labPdfUrl,
  PatientGlucose, PatientLabs, PatientLanguage, recordPastAssessment, reviewAssessment, scanUrl, ScoreTrends, setBPGoal,
  setPatientLanguage, syncLabs, todayIso, uploadLabPdf,
} from "@/lib/herald";
import { Sparkline } from "@/components/Sparkline";
import { Badge, Button, Card, Empty, ErrorNote, Stat } from "@/components/ui/kit";

const input = "rounded-lg border border-silver-200 bg-surface px-2.5 py-1.5 text-sm focus:border-sapphire-600 focus:outline-none";
const SOURCE_LABEL: Record<string, string> = { portal: "Answered in portal", recorded: "Filed by staff", imported: "Imported" };
const FLAG_LABEL: Record<string, string> = { self_harm: "Self-harm answer", urgent_symptoms: "Urgent symptoms reported" };

/** BP goal and language, in one line above the chart tabs. */
export function PatientSettingsBar({ pid, goal, individual, language, onSaved }: {
  pid: string; goal: { systolic: number; diastolic: number }; individual: boolean; language: PatientLanguage; onSaved: () => void;
}) {
  const [editing, setEditing] = useState(false);
  const [sys, setSys] = useState(String(goal.systolic));
  const [dia, setDia] = useState(String(goal.diastolic));
  const [error, setError] = useState<string | null>(null);
  const save = async (clear = false) => {
    try {
      await setBPGoal(pid, clear ? { systolic: null, diastolic: null } : { systolic: Number(sys), diastolic: Number(dia) });
      setEditing(false); setError(null); onSaved();
    } catch (e) { setError((e as Error).message); }
  };
  return (
    <div className="mb-3 flex flex-wrap items-center gap-x-5 gap-y-2 text-sm text-slate-600">
      {!editing ? (
        <span className="flex items-center gap-2">
          Home BP goal: <strong className="text-slate-900">under {goal.systolic}/{goal.diastolic}</strong>
          <Badge tone={individual ? "sapphire" : "slate"}>{individual ? "Set for this patient" : "Clinic goal"}</Badge>
          <Button tone="ghost" onClick={() => setEditing(true)}>Change</Button>
        </span>
      ) : (
        <span className="flex flex-wrap items-center gap-2">
          Goal under
          <input aria-label="Systolic goal" className={`${input} w-16`} value={sys} onChange={(e) => setSys(e.target.value)} inputMode="numeric" />/
          <input aria-label="Diastolic goal" className={`${input} w-16`} value={dia} onChange={(e) => setDia(e.target.value)} inputMode="numeric" />
          <Button onClick={() => save()}>Save</Button>
          {individual && <Button tone="secondary" onClick={() => save(true)}>Use clinic goal</Button>}
          <Button tone="ghost" onClick={() => setEditing(false)}>Cancel</Button>
        </span>
      )}
      <label className="flex items-center gap-2">
        Patient's language
        <select className={input} value={language} onChange={async (e) => {
          try { await setPatientLanguage(pid, e.target.value as PatientLanguage); onSaved(); } catch (err) { setError((err as Error).message); }
        }}>
          <option value="en">English</option><option value="es">Español (Spanish)</option>
        </select>
      </label>
      <ErrorNote message={error} />
    </div>
  );
}

// ---------- assessments ----------

export function AssessmentsTab({ pid }: { pid: string }) {
  const [forms, setForms] = useState<AssessmentFormInfo[]>([]);
  const [items, setItems] = useState<AssessmentItem[]>([]);
  const [trends, setTrends] = useState<ScoreTrends>({});
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [mode, setMode] = useState<"send" | "file">("send");
  const [open, setOpen] = useState<string | null>(null);
  const load = useCallback(async () => {
    try {
      const [f, a] = await Promise.all([getAssessmentForms(), getPatientAssessments(pid)]);
      setForms(f.forms); setItems(a.assessments); setTrends(a.score_trends); setError(null);
    } catch (e) { setError((e as Error).message); }
  }, [pid]);
  useEffect(() => { load(); }, [load]);
  const name = (key: string) => forms.find((f) => f.key === key)?.name || key;

  return (
    <div className="space-y-4">
      <ErrorNote message={error} />
      {notice && <p className="rounded-lg border border-emerald-200 bg-emerald-50 px-3 py-2 text-sm text-emerald-800">{notice}</p>}
      {Object.keys(trends).length > 0 && (
        <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
          {Object.entries(trends).map(([key, pts]) => {
            const last = pts[pts.length - 1];
            return (
              <Card key={key} className="p-4">
                <p className="text-xs font-medium uppercase tracking-wide text-slate-500">{name(key)}</p>
                <p className="mt-1 text-2xl font-semibold tabular-nums text-slate-900">{last.score}</p>
                <p className="text-sm text-slate-600">{last.band || "No band"} · {fmtDay(last.date)}</p>
                <div className="mt-2"><Sparkline points={pts.map((p) => ({ date: p.date, value: p.score }))} /></div>
              </Card>
            );
          })}
        </div>
      )}
      <Card className="p-4">
        <div className="mb-3 flex gap-1" role="tablist">
          {(["send", "file"] as const).map((m) => (
            <button key={m} type="button" role="tab" aria-selected={mode === m} onClick={() => setMode(m)}
              className={`rounded-lg px-3 py-1.5 text-sm font-medium ${mode === m ? "bg-sapphire-700 text-white" : "text-slate-600 hover:bg-canvas"}`}>
              {m === "send" ? "Send a questionnaire" : "File a past result"}
            </button>
          ))}
        </div>
        {mode === "send"
          ? <SendForm pid={pid} forms={forms} onDone={(msg) => { setNotice(msg); load(); }} onError={setError} />
          : <FileForm pid={pid} forms={forms} onDone={(msg) => { setNotice(msg); load(); }} onError={setError} />}
      </Card>
      <Card className="overflow-hidden">
        <h2 className="border-b border-silver-200 px-4 py-3 text-sm font-semibold text-slate-900">History</h2>
        {items.length === 0 ? <p className="px-4 py-6 text-sm text-slate-500">No questionnaires yet.</p> : (
          <ul className="divide-y divide-silver-100">
            {items.map((a) => (
              <li key={a.id} className="px-4 py-3">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div>
                    <p className="text-sm font-medium text-slate-900">{a.form_name}</p>
                    <p className="text-xs text-slate-500">
                      {a.status === "assigned" ? `Waiting for the patient · due ${fmtDay(a.due_on)}` :
                        a.status === "cancelled" ? "Cancelled" : `${SOURCE_LABEL[a.source] || a.source} · ${fmtDay(a.completed_at!)}`}
                      {a.source_note ? ` · ${a.source_note}` : ""}{a.repeat_every_days ? ` · repeats every ${a.repeat_every_days} days` : ""}
                    </p>
                  </div>
                  <div className="flex flex-wrap items-center gap-2">
                    {a.flags.map((f) => <Badge key={f} tone="rose"><AlertTriangle className="h-3 w-3" /> {FLAG_LABEL[f] || f}</Badge>)}
                    {a.score != null && <Badge tone="sapphire">{a.score} · {a.band}</Badge>}
                    {a.document_id && <a href={scanUrl(a.document_id)} target="_blank" rel="noreferrer" className="text-xs font-medium text-sapphire-700 hover:underline"><Paperclip className="inline h-3 w-3" /> Scan</a>}
                    {a.status === "completed" && <Button tone="ghost" onClick={() => setOpen(open === a.id ? null : a.id)}>{open === a.id ? "Hide answers" : "Answers"}</Button>}
                    {a.status === "completed" && !a.reviewed_at && <Button tone="secondary" onClick={async () => { await reviewAssessment(a.id); load(); }}><CheckCircle2 className="h-4 w-4" /> Mark reviewed</Button>}
                    {a.status === "completed" && !a.document_id && a.source !== "portal" && <AttachScan id={a.id} onDone={load} />}
                    {a.status === "assigned" && <Button tone="ghost" onClick={async () => { await cancelAssessment(a.id); load(); }}>Cancel</Button>}
                  </div>
                </div>
                {open === a.id && <Answers id={a.id} />}
              </li>
            ))}
          </ul>
        )}
      </Card>
      <p className="text-xs text-slate-500">Scores are screening results to review, not a diagnosis.</p>
    </div>
  );
}

function SendForm({ pid, forms, onDone, onError }: { pid: string; forms: AssessmentFormInfo[]; onDone: (m: string) => void; onError: (e: string) => void }) {
  const [key, setKey] = useState("");
  const [repeat, setRepeat] = useState("");
  const [text, setText] = useState(true);
  return (
    <div className="flex flex-wrap items-end gap-3">
      <label className="text-sm text-slate-600">Questionnaire<br />
        <select className={`${input} min-w-[260px]`} value={key} onChange={(e) => setKey(e.target.value)}>
          <option value="">Choose…</option>
          {forms.map((f) => <option key={f.key} value={f.key}>{f.name} ({f.minutes} min)</option>)}
        </select>
      </label>
      <label className="text-sm text-slate-600">Repeat<br />
        <select className={input} value={repeat} onChange={(e) => setRepeat(e.target.value)}>
          <option value="">Once</option><option value="30">Every month</option><option value="90">Every 3 months</option><option value="180">Every 6 months</option>
        </select>
      </label>
      <label className="flex items-center gap-2 pb-1.5 text-sm text-slate-600"><input type="checkbox" checked={text} onChange={(e) => setText(e.target.checked)} /> Text the patient a link</label>
      <Button disabled={!key} onClick={async () => {
        try {
          const r = await assignAssessment(pid, { form_key: key, repeat_every_days: repeat ? Number(repeat) : null, notify_patient: text });
          onDone(r.patient_texted ? "Sent. The patient was texted a link to their portal." : "Sent. It is waiting in the patient's portal.");
          setKey("");
        } catch (e) { onError((e as Error).message); }
      }}><Send className="h-4 w-4" /> Send</Button>
      {key && <p className="w-full text-xs text-slate-500">{forms.find((f) => f.key === key)?.description}</p>}
    </div>
  );
}

/** For a questionnaire the patient already did elsewhere: paper, EHR, another program. */
function FileForm({ pid, forms, onDone, onError }: { pid: string; forms: AssessmentFormInfo[]; onDone: (m: string) => void; onError: (e: string) => void }) {
  const scoredForms = forms.filter((f) => f.scored);
  const [key, setKey] = useState("");
  const [day, setDay] = useState(todayIso());
  const [score, setScore] = useState("");
  const [note, setNote] = useState("");
  const [scan, setScan] = useState<File | null>(null);
  return (
    <div className="space-y-3">
      <div className="flex flex-wrap items-end gap-3">
        <label className="text-sm text-slate-600">Questionnaire<br />
          <select className={`${input} min-w-[240px]`} value={key} onChange={(e) => setKey(e.target.value)}>
            <option value="">Choose…</option>
            {scoredForms.map((f) => <option key={f.key} value={f.key}>{f.name}</option>)}
          </select>
        </label>
        <label className="text-sm text-slate-600">Date completed<br /><input type="date" className={input} value={day} max={todayIso()} onChange={(e) => setDay(e.target.value)} /></label>
        <label className="text-sm text-slate-600">Total score<br /><input className={`${input} w-24`} inputMode="decimal" value={score} onChange={(e) => setScore(e.target.value)} /></label>
        <label className="text-sm text-slate-600">Where it came from<br /><input className={`${input} w-64`} placeholder="Paper form at intake visit" value={note} onChange={(e) => setNote(e.target.value)} /></label>
        <label className="text-sm text-slate-600">Scanned form (optional)<br /><input type="file" accept="application/pdf,image/jpeg,image/png" onChange={(e) => setScan(e.target.files?.[0] || null)} className="text-sm" /></label>
      </div>
      <Button disabled={!key || !day || score === ""} onClick={async () => {
        try {
          const a = await recordPastAssessment(pid, { form_key: key, completed_on: day, total_score: Number(score), note: note || undefined });
          if (scan) await attachAssessmentScan(a.id, scan);
          onDone(`Filed: ${a.form_name} ${a.score} (${a.band}). It now counts in trends, the cohort dashboard and visit prep.`);
          setKey(""); setScore(""); setNote(""); setScan(null);
        } catch (e) { onError((e as Error).message); }
      }}>File result</Button>
      <p className="text-xs text-slate-500">Many at once? Import a spreadsheet from the Assessments page.</p>
    </div>
  );
}

function AttachScan({ id, onDone }: { id: string; onDone: () => void }) {
  return (
    <label className="inline-flex cursor-pointer items-center gap-1 text-xs font-medium text-sapphire-700 hover:underline">
      <Paperclip className="h-3 w-3" /> Attach scan
      <input type="file" className="hidden" accept="application/pdf,image/jpeg,image/png"
        onChange={async (e) => { const f = e.target.files?.[0]; if (f) { await attachAssessmentScan(id, f); onDone(); } }} />
    </label>
  );
}

function Answers({ id }: { id: string }) {
  const [detail, setDetail] = useState<Awaited<ReturnType<typeof getAssessmentDetail>> | null>(null);
  useEffect(() => { getAssessmentDetail(id).then(setDetail).catch(() => setDetail(null)); }, [id]);
  if (!detail) return null;
  if (!Object.keys(detail.answers).length) return <p className="mt-2 text-xs text-slate-500">Filed as a total score; item answers were not entered.</p>;
  return (
    <dl className="mt-3 grid gap-x-6 gap-y-1.5 rounded-lg bg-canvas p-3 text-sm sm:grid-cols-2">
      {detail.form.questions.filter((q) => q.id in detail.answers).map((q) => {
        const v = detail.answers[q.id];
        const label = q.options ? (Array.isArray(v) ? v.map((x) => q.options!.find((o) => o.value === x)?.label ?? x).join(", ")
          : q.options.find((o) => o.value === v)?.label ?? String(v)) : String(v);
        return <div key={q.id}><dt className="text-xs text-slate-500">{q.text}</dt><dd className="font-medium text-slate-900">{label}</dd></div>;
      })}
    </dl>
  );
}

// ---------- labs ----------

export function LabsTab({ pid }: { pid: string }) {
  const [labs, setLabs] = useState<PatientLabs | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [code, setCode] = useState("");
  const [value, setValue] = useState("");
  const [day, setDay] = useState(todayIso());
  const [edits, setEdits] = useState<Record<string, string>>({});
  const load = useCallback(async () => {
    try { setLabs(await getPatientLabs(pid)); setError(null); } catch (e) { setError((e as Error).message); }
  }, [pid]);
  useEffect(() => { load(); }, [load]);
  if (!labs) return <ErrorNote message={error} />;
  const flagTone = (f: string | null) => (f === "H" || f === "L" || f === "A" ? "amber" : f === "N" ? "emerald" : "slate");
  const flagText = (f: string | null) => ({ H: "High", L: "Low", A: "Abnormal", N: "In range" } as Record<string, string>)[f || ""] || "No range";

  return (
    <div className="space-y-4">
      <ErrorNote message={error} />
      {notice && <p className="rounded-lg border border-emerald-200 bg-emerald-50 px-3 py-2 text-sm text-emerald-800">{notice}</p>}
      <Card className="flex flex-wrap items-center gap-3 p-4">
        <label className="inline-flex cursor-pointer items-center gap-1.5 rounded-lg bg-sapphire-700 px-3 py-1.5 text-sm font-medium text-white shadow-sm hover:bg-sapphire-800">
          <FileUp className="h-4 w-4" /> {busy ? "Reading…" : "Upload lab report (PDF)"}
          <input type="file" accept="application/pdf" className="hidden" disabled={busy} onChange={async (e) => {
            const f = e.target.files?.[0]; if (!f) return;
            setBusy(true);
            try {
              const r = await uploadLabPdf(pid, f);
              setNotice(`${r.lab_name ? r.lab_name + " report. " : ""}${r.drafts.length} values found${r.collected_on_found ? ` (collected ${fmtDay(r.collected_on)})` : " — no collection date found, check it"}. ${r.note}`);
              load();
            } catch (err) { setError((err as Error).message); } finally { setBusy(false); e.target.value = ""; }
          }} />
        </label>
        <Button tone="secondary" disabled={!labs.ehr_connected} onClick={async () => {
          try { const r = await syncLabs(pid); setNotice(r.results != null ? `${r.results} results pulled from the EHR.` : "EHR checked."); load(); }
          catch (err) { setError((err as Error).message); }
        }}><RefreshCw className="h-4 w-4" /> Pull from EHR</Button>
        {!labs.ehr_connected && <span className="text-xs text-slate-500">Connect the EHR in Settings to pull results automatically.</span>}
        <span className="ml-auto flex flex-wrap items-center gap-2">
          <select className={input} value={code} onChange={(e) => setCode(e.target.value)} aria-label="Test">
            <option value="">Add one value…</option>
            {labs.known_markers.map((m) => <option key={m.code} value={m.code}>{m.name} ({m.unit})</option>)}
          </select>
          <input className={`${input} w-20`} inputMode="decimal" placeholder="Value" value={value} onChange={(e) => setValue(e.target.value)} aria-label="Value" />
          <input type="date" className={input} value={day} max={todayIso()} onChange={(e) => setDay(e.target.value)} aria-label="Collected on" />
          <Button tone="secondary" disabled={!code || value === ""} onClick={async () => {
            try { await addLab(pid, { code, value: Number(value), collected_on: day }); setCode(""); setValue(""); load(); }
            catch (err) { setError((err as Error).message); }
          }}>Add</Button>
        </span>
      </Card>

      {labs.drafts.length > 0 && (
        <Card className="overflow-hidden border-amber-200">
          <h2 className="border-b border-amber-200 bg-amber-50 px-4 py-3 text-sm font-semibold text-amber-900">Check these values against the report, then confirm ({labs.drafts.length})</h2>
          <table className="w-full text-sm">
            <tbody className="divide-y divide-silver-100">
              {labs.drafts.map((d) => (
                <tr key={d.id}>
                  <td className="px-4 py-2 font-medium text-slate-900">{d.name}</td>
                  <td className="px-4 py-2"><input className={`${input} w-24 tabular-nums`} value={edits[d.id] ?? String(d.value ?? "")}
                    onChange={(e) => setEdits({ ...edits, [d.id]: e.target.value })} aria-label={`${d.name} value`} /> <span className="text-slate-500">{d.unit}</span></td>
                  <td className="px-4 py-2 text-slate-500">{d.ref_text || "no range"} · {fmtDay(d.collected_at)}</td>
                  <td className="px-4 py-2 text-right">
                    {d.document_id && <a className="mr-3 text-xs text-sapphire-700 hover:underline" href={labPdfUrl(d.document_id)} target="_blank" rel="noreferrer">Report</a>}
                    <Button onClick={async () => { await confirmLab(d.id, edits[d.id] != null ? { value: Number(edits[d.id]) } : {}); load(); }}>Confirm</Button>{" "}
                    <Button tone="ghost" onClick={async () => { await discardLab(d.id); load(); }}>Discard</Button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </Card>
      )}

      {labs.markers.length === 0 ? <Empty title="No lab results yet" body="Upload a Quest or Labcorp PDF, pull from the EHR, or add a value by hand." /> : (
        <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
          {labs.markers.map((m) => (
            <Card key={m.code} className="p-4">
              <div className="flex items-start justify-between gap-2">
                <div><p className="text-sm font-semibold text-slate-900">{m.name}</p><p className="text-xs text-slate-500">{m.plain_name}</p></div>
                <Badge tone={flagTone(m.latest.flag)}>{flagText(m.latest.flag)}</Badge>
              </div>
              <p className="mt-2 text-2xl font-semibold tabular-nums text-slate-900">{m.latest.value ?? "—"} <span className="text-sm font-normal text-slate-500">{m.unit}</span></p>
              <p className="text-xs text-slate-500">{fmtDay(m.latest.date)} · range {m.latest.ref_low ?? ""}{m.latest.ref_low != null && m.latest.ref_high != null ? "–" : m.latest.ref_high != null ? "under " : m.latest.ref_low != null ? " or more" : "not given"}{m.latest.ref_high ?? ""} · {m.history.length} result{m.history.length === 1 ? "" : "s"}</p>
              <div className="mt-2"><Sparkline points={m.history.filter((h) => h.value != null).map((h) => ({ date: h.date, value: h.value as number }))} /></div>
            </Card>
          ))}
        </div>
      )}
      {labs.documents.length > 0 && (
        <Card className="p-4">
          <h2 className="mb-2 text-sm font-semibold text-slate-900">Uploaded reports</h2>
          <ul className="space-y-1 text-sm">
            {labs.documents.map((d) => (
              <li key={d.id} className="flex flex-wrap items-center gap-2">
                <a className="text-sapphire-700 hover:underline" href={labPdfUrl(d.id)} target="_blank" rel="noreferrer">{d.filename}</a>
                <span className="text-xs text-slate-500">{d.lab_name ? `${d.lab_name} · ` : ""}{fmtDay(d.uploaded_at)} · {d.extracted} values</span>
                <Badge tone={d.status === "reviewed" ? "emerald" : "amber"}>{d.status === "reviewed" ? "Reviewed" : "Needs review"}</Badge>
              </li>
            ))}
          </ul>
        </Card>
      )}
    </div>
  );
}

// ---------- glucose (Dexcom) ----------

export function GlucoseTab({ pid }: { pid: string }) {
  const [days, setDays] = useState(14);
  const [g, setG] = useState<PatientGlucose | null>(null);
  const [error, setError] = useState<string | null>(null);
  useEffect(() => { getPatientGlucose(pid, days).then(setG).catch((e) => setError((e as Error).message)); }, [pid, days]);
  if (!g) return <ErrorNote message={error} />;
  const c = g.connection, s = g.summary, t = g.targets;
  if (!c && !s) return <Empty title="No continuous glucose monitor connected" body="The patient can connect their Dexcom (G6, G7 or Stelo) from their portal under Devices." />;
  return (
    <div className="space-y-4">
      {c && c.status !== "active" && (
        <p className="rounded-lg border border-amber-200 bg-amber-50 px-3 py-2 text-sm text-amber-900">
          Dexcom needs the patient to reconnect{c.last_error ? ` (${c.last_error})` : ""}. Newer readings are missing, not normal.
        </p>
      )}
      <div className="flex items-center justify-between">
        <p className="text-sm text-slate-600">Dexcom · {c?.synced_through ? `synced ${fmtDay(c.synced_through)}` : "not synced yet"}</p>
        <select className={input} value={days} onChange={(e) => setDays(Number(e.target.value))}><option value={14}>14 days</option><option value={30}>30 days</option><option value={90}>90 days</option></select>
      </div>
      {!s ? <Empty title="No glucose readings in this period" body="Missing readings are shown as missing, never as in range." /> : (
        <>
          <div className="grid gap-3 sm:grid-cols-3 lg:grid-cols-6">
            <Stat label="Time in range 70–180" value={`${s.time_in_range_pct}%`} tone={s.time_in_range_pct >= t.time_in_range_pct ? "emerald" : "amber"} hint={`Goal over ${t.time_in_range_pct}%`} />
            <Stat label="Below 70" value={`${s.time_below_pct}%`} tone={s.time_below_pct > t.time_below_pct ? "rose" : "emerald"} hint={`Goal under ${t.time_below_pct}%`} />
            <Stat label="Below 54" value={`${s.time_very_low_pct}%`} tone={s.time_very_low_pct > t.time_very_low_pct ? "rose" : "emerald"} hint={`Goal under ${t.time_very_low_pct}%`} />
            <Stat label="Above 180" value={`${s.time_above_pct}%`} />
            <Stat label="Average · GMI" value={`${s.mean_mg_dl} · ${s.gmi_pct}%`} hint="GMI estimates A1c from CGM" />
            <Stat label="Variability (CV)" value={s.cv_pct != null ? `${s.cv_pct}%` : "—"} tone={s.cv_pct != null && s.cv_pct > t.cv_pct ? "amber" : undefined} hint={`Sensor worn ${s.wear_pct}% · ${s.days_with_data} days`} />
          </div>
          <Card className="p-4">
            <h2 className="mb-2 text-sm font-semibold text-slate-900">Daily time in range</h2>
            <div className="flex h-40 items-end gap-1" role="img" aria-label="Daily time in range, below and above">
              {g.days.map((d) => (
                <div key={d.day} className="flex h-full flex-1 flex-col justify-end" title={`${fmtDay(d.day)}: ${d.time_in_range_pct}% in range, ${d.time_below_pct}% low, ${d.time_above_pct}% high`}>
                  <div className="bg-amber-400" style={{ height: `${d.time_above_pct}%` }} />
                  <div className="bg-emerald-600" style={{ height: `${d.time_in_range_pct}%` }} />
                  <div className="bg-rose-600" style={{ height: `${d.time_below_pct}%` }} />
                </div>
              ))}
            </div>
            <p className="mt-2 flex gap-4 text-xs text-slate-500"><span><span className="mr-1 inline-block h-2 w-2 bg-emerald-600" />In range</span><span><span className="mr-1 inline-block h-2 w-2 bg-amber-400" />Above 180</span><span><span className="mr-1 inline-block h-2 w-2 bg-rose-600" />Below 70</span></p>
          </Card>
          <p className="text-xs text-slate-500">Targets from the international consensus on time in range (most adults with diabetes). Set individual targets in the care plan.</p>
        </>
      )}
    </div>
  );
}
