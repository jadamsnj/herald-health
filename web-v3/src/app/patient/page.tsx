"use client";

import React, { useCallback, useEffect, useState } from "react";
import Link from "next/link";
import { ArrowDownRight, ArrowUpRight, Clock, Eye, ListChecks, MessageSquare, Plus, Tag, X } from "lucide-react";
import {
  addStaffNote, ClinicNote, completeTask, createNoteTemplate, createTask, fmtDateTime, fmtDay, fmtMetric, getNoteTemplates,
  getPatientChart, getPatientView, getStaffNotes, logTime, MetricCard, MyData, NoteTemplateItem, PatientChart, setPatientTags,
} from "@/lib/herald";
import { BPChart } from "@/components/BPChart";
import { Sparkline } from "@/components/Sparkline";
import { Badge, Button, Card, ClinicShell, Empty, ErrorNote, Stat, bpTone } from "@/components/ui/kit";
import { PREVENTIVE_METRIC_ORDER, metricHelp } from "@/lib/preventiveMetrics";
import { AssessmentsTab, GlucoseTab, LabsTab, PatientSettingsBar } from "@/components/ChartTabs";
import { NextStepTab } from "@/components/AgentPanel";

const TABS = ["overview", "next", "assessments", "labs", "glucose", "alerts", "notes", "tasks", "journal", "time", "visits"] as const;
type TabId = (typeof TABS)[number];
const TAB_LABEL: Record<TabId, string> = { overview: "Overview", next: "Next step", assessments: "Assessments", labs: "Labs", glucose: "Glucose", alerts: "Alert history", notes: "Notes", tasks: "Tasks",
  journal: "Check-ins", time: "Time log", visits: "Visits" };
const PERIODS = [7, 14, 30, 90];
const plural = (n: number, word: string) => `${n} ${word}${n === 1 ? "" : "s"}`;
const ACTIVITY_LABEL: Record<string, string> = { data_review: "Data review", call: "Phone call", message: "Messaging", visit_prep: "Visit prep", other: "Other" };

/** One patient's chart: their home and wearable metrics against their own history, and everything the team owes them. */
export default function PatientChartPage() {
  const [pid, setPid] = useState<string | null>(null);
  const [tab, setTab] = useState<TabId>("overview");
  const [days, setDays] = useState(30);
  const [chart, setChart] = useState<PatientChart | null>(null);
  const [bp, setBp] = useState<MyData["blood_pressure"]>([]);
  const [error, setError] = useState<string | null>(null);
  const [preview, setPreview] = useState<(MyData & { patient_name: string }) | null>(null);

  useEffect(() => {
    const params = new URLSearchParams(window.location.search);
    setPid(params.get("id"));
    const t = params.get("tab") as TabId | null;
    if (t && TABS.includes(t)) setTab(t);
  }, []);

  const load = useCallback(async () => {
    if (!pid) return;
    try {
      const [c, view] = await Promise.all([getPatientChart(pid, days), getPatientView(pid)]);
      setChart(c); setBp(view.blood_pressure); setError(null);
    } catch (e) { setError((e as Error).message); }
  }, [pid, days]);
  useEffect(() => { load(); }, [load]);

  if (!pid) return <ClinicShell title="Patient"><Empty title="No patient selected" body="Open a patient from the Patients list." /></ClinicShell>;
  if (!chart) return <ClinicShell title="Patient"><ErrorNote message={error} /></ClinicShell>;
  const p = chart.patient;
  const openTasks = chart.tasks.filter((t) => t.status === "open").length;

  return (
    <ClinicShell
      title={p.name}
      subtitle={`Age ${p.age} · ${plural(chart.alert_history.filter((a) => a.status === "open").length, "open alert")} · ${plural(openTasks, "open task")} · ${chart.time_log.month_minutes} min logged this month`}
      actions={<>
        <Link href={`/inbox?patient=${encodeURIComponent(pid)}`} className="inline-flex items-center gap-1.5 rounded-lg border border-silver-200 bg-surface px-3 py-1.5 text-sm font-medium text-slate-700 shadow-sm hover:bg-silver-100">
          <MessageSquare className="h-4 w-4" /> Message
        </Link>
        <Button tone="secondary" onClick={async () => setPreview(await getPatientView(pid))}><Eye className="h-4 w-4" /> View as patient</Button>
      </>}
    >
      <ErrorNote message={error} />
      <TagEditor pid={pid} tags={p.tags} onSaved={load} />
      <PatientSettingsBar pid={pid} goal={chart.preventive.bp_target} individual={Boolean(p.bp_goal_individual)}
        language={p.language || "en"} onSaved={load} />
      <nav className="mb-4 flex flex-wrap gap-1 border-b border-silver-200" aria-label="Patient chart sections">
        {TABS.map((t) => (
          <button key={t} type="button" onClick={() => setTab(t)} aria-current={tab === t ? "page" : undefined}
            className={`-mb-px border-b-2 px-3 py-2 text-sm font-medium ${tab === t ? "border-sapphire-700 text-sapphire-800" : "border-transparent text-slate-500 hover:text-slate-800"}`}>
            {TAB_LABEL[t]}{t === "tasks" && openTasks ? ` (${openTasks})` : ""}
          </button>
        ))}
      </nav>

      {tab === "overview" && <Overview chart={chart} bp={bp} days={days} setDays={setDays} />}
      {tab === "next" && <NextStepTab pid={pid} />}
      {tab === "assessments" && <AssessmentsTab pid={pid} />}
      {tab === "labs" && <LabsTab pid={pid} />}
      {tab === "glucose" && <GlucoseTab pid={pid} />}
      {tab === "alerts" && <AlertHistory chart={chart} />}
      {tab === "notes" && <NotesTab pid={pid} />}
      {tab === "tasks" && <TasksTab pid={pid} chart={chart} onChange={load} />}
      {tab === "journal" && <Journal chart={chart} />}
      {tab === "time" && <TimeTab pid={pid} chart={chart} onChange={load} />}
      {tab === "visits" && <Visits chart={chart} />}

      {preview && <PatientPreview data={preview} onClose={() => setPreview(null)} />}
    </ClinicShell>
  );
}

function TagEditor({ pid, tags, onSaved }: { pid: string; tags: string[]; onSaved: () => void }) {
  const [draft, setDraft] = useState("");
  const save = async (next: string[]) => { await setPatientTags(pid, next); onSaved(); };
  return (
    <div className="mb-4 flex flex-wrap items-center gap-1.5">
      <Tag className="h-4 w-4 text-slate-400" aria-hidden />
      {tags.map((t) => (
        <span key={t} className="inline-flex items-center gap-1 rounded-full border border-silver-200 bg-surface px-2.5 py-0.5 text-xs text-slate-700">
          <Link href={`/patients?tag=${encodeURIComponent(t)}`} className="hover:underline">{t}</Link>
          <button type="button" aria-label={`Remove tag ${t}`} onClick={() => save(tags.filter((x) => x !== t))}><X className="h-3 w-3" /></button>
        </span>
      ))}
      <form onSubmit={(e) => { e.preventDefault(); if (draft.trim()) { save([...tags, draft.trim()]); setDraft(""); } }}>
        <input value={draft} onChange={(e) => setDraft(e.target.value)} placeholder="Add tag" aria-label="Add tag"
          className="w-28 rounded-full border border-dashed border-silver-300 bg-transparent px-2.5 py-0.5 text-xs focus:border-sapphire-600 focus:outline-none" />
      </form>
    </div>
  );
}

function Change({ m }: { m: MetricCard }) {
  if (m.change_pct == null) return <span className="text-[11px] text-slate-400">No earlier period to compare</span>;
  const up = m.change_pct > 0;
  const Icon = up ? ArrowUpRight : ArrowDownRight;
  return <span className="inline-flex items-center gap-0.5 text-[11px] text-slate-600"><Icon className="h-3 w-3" />{Math.abs(m.change_pct)}% vs prior period ({fmtMetric(m.previous_average, m.unit)})</span>;
}

function Overview({ chart, bp, days, setDays }: { chart: PatientChart; bp: MyData["blood_pressure"]; days: number; setDays: (d: number) => void }) {
  const ids = PREVENTIVE_METRIC_ORDER.filter((id) => chart.metrics[id]);
  const extra = Object.keys(chart.metrics).filter((id) => !ids.includes(id));
  const sys = chart.metrics.systolic, dia = chart.metrics.diastolic;
  const pv = chart.preventive;
  const trend = pv.bp_trend === "up" ? "Rising" : pv.bp_trend === "down" ? "Falling" : pv.bp_trend === "flat" ? "Steady" : "Not enough readings";
  const office = chart.office_bp || [];
  return (
    <div className="space-y-4">
      {chart.patient.enrollment === "comparison" && (
        <p className="rounded-lg border border-silver-200 bg-silver-100 px-3 py-2 text-sm text-slate-700">
          Comparison group: imported for studies, not enrolled. No invites, alerts or agent suggestions. Trends below come from imported clinic data.
        </p>
      )}
      {office.length > 0 && (
        <Card className="p-4">
          <h2 className="mb-2 text-sm font-semibold text-slate-900">Office BP (imported clinic readings, kept apart from home BP)</h2>
          <div className="flex flex-wrap gap-2">
            {office.slice(-12).map((o) => (
              <span key={o.date} className="rounded-lg border border-silver-200 px-2.5 py-1.5 text-sm tabular-nums">
                <span className="font-semibold text-slate-900">{Math.round(o.systolic)}/{o.diastolic != null ? Math.round(o.diastolic) : "—"}</span>
                <span className="ml-1.5 text-xs text-slate-500">{fmtDay(o.date)}</span>
              </span>
            ))}
          </div>
          {office.length > 12 && <p className="mt-1 text-xs text-slate-500">Latest 12 of {office.length} readings.</p>}
        </Card>
      )}
      <Card className="p-4">
        <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
          <Stat label="Home BP, last 7 days" tone={pv.bp_7d ? (pv.bp_at_target ? "emerald" : bpTone(pv.bp_7d.systolic, pv.bp_7d.diastolic)) : "amber"}
            value={pv.bp_7d ? `${pv.bp_7d.systolic}/${pv.bp_7d.diastolic ?? "—"}` : "No readings"}
            hint={pv.bp_7d ? `Goal under ${pv.bp_target.systolic}/${pv.bp_target.diastolic} · ${pv.bp_7d.days} of 7 days` : pv.days_since_reading == null ? "Never measured" : `None for ${pv.days_since_reading} days`} />
          <Stat label="BP trend, 21 days" value={trend}
            hint={pv.bp_trend_per_week != null ? `${pv.bp_trend_per_week > 0 ? "+" : ""}${pv.bp_trend_per_week} mmHg a week · spread ±${pv.bp_variability_sd ?? "—"}` : "Needs 7 days of readings"} />
          <Stat label="Follow-ups" tone={pv.followups_overdue ? "rose" : undefined}
            value={pv.followups_overdue ? `${pv.followup_overdue_days} days overdue` : "None overdue"} hint={`${chart.tasks.filter((t) => t.status === "open").length} open`} />
          <Stat label="Reading days, last 30" value={`${pv.reading_days_30} of 30`} tone={pv.reading_days_30 < 12 ? "amber" : undefined}
            hint={pv.days_since_reading ? `Last reading ${pv.days_since_reading} days ago` : pv.days_since_reading === 0 ? "Measured today" : "No readings yet"} />
        </div>
        <p className="mt-3 text-sm text-slate-700">
          <span className="font-semibold">{pv.next_action ? `Next step: ${pv.next_action}.` : "On track."}</span> {pv.next_action ? pv.next_action_why : ""}
        </p>
      </Card>
      <div className="flex items-center justify-between">
        <h2 className="text-sm font-semibold text-slate-900">Last {days} days compared with the {days} days before</h2>
        <div className="flex rounded-lg border border-silver-200 bg-surface p-1 text-sm">
          {PERIODS.map((d) => (
            <button key={d} type="button" onClick={() => setDays(d)} className={`rounded-md px-2.5 py-0.5 ${days === d ? "bg-sapphire-700 text-white" : "text-slate-600"}`}>{d}d</button>
          ))}
        </div>
      </div>
      {ids.length + extra.length === 0 && <Empty title="No readings yet" body="Readings appear here once the patient's cuff, scale or wearable syncs." />}
      {sys && (
        <Card className="p-4">
          <div className="flex flex-wrap items-baseline justify-between gap-2">
            <h3 className="text-sm font-semibold text-slate-900">Home blood pressure</h3>
            <div className="flex items-center gap-2">
              <Badge tone={bpTone(sys.average, dia?.average)}>Average {fmtMetric(sys.average)}/{fmtMetric(dia?.average)} mmHg</Badge>
              <Change m={sys} />
            </div>
          </div>
          <BPChart points={bp.filter((r) => r.measured_at >= new Date(Date.now() - days * 864e5).toISOString())} />
        </Card>
      )}
      <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
        {[...ids, ...extra].filter((id) => id !== "systolic" && id !== "diastolic").map((id) => {
          const m = chart.metrics[id];
          return (
            <Card key={id} className="p-4">
              <p className="text-xs font-medium text-slate-500">{m.label}{id === "hrv" ? " · background only" : ""}</p>
              <p className="mt-1 text-2xl font-semibold tabular-nums text-slate-900">{fmtMetric(m.latest?.value, m.unit)}<span className="ml-1 text-xs font-normal text-slate-500">{m.unit === "min" ? "" : m.unit}</span></p>
              <p className="text-[11px] text-slate-500">{m.latest ? `Latest ${fmtDay(m.latest.date)}` : ""} · avg {fmtMetric(m.average, m.unit)} · {m.days_with_data} days</p>
              <div className="my-2"><Sparkline points={m.series} /></div>
              <Change m={m} />
              {metricHelp(id) && <p className="mt-1 text-[11px] text-slate-500">{metricHelp(id)}</p>}
            </Card>
          );
        })}
      </div>
    </div>
  );
}

function AlertHistory({ chart }: { chart: PatientChart }) {
  if (!chart.alert_history.length) return <Empty title="No alerts for this patient" />;
  return (
    <Card className="divide-y divide-silver-100">
      {chart.alert_history.map((a) => (
        <div key={a.id} className="flex flex-wrap items-center justify-between gap-2 p-4">
          <div>
            <p className="text-sm font-medium text-slate-900">{a.name}</p>
            <p className="text-xs text-slate-500">{fmtDateTime(a.at)}{typeof a.detail.text === "string" ? ` · ${a.detail.text}` : ""}</p>
          </div>
          <Badge tone={a.status === "open" ? "rose" : "slate"}>{a.status}</Badge>
        </div>
      ))}
    </Card>
  );
}

function NotesTab({ pid }: { pid: string }) {
  const [notes, setNotes] = useState<ClinicNote[]>([]);
  const [templates, setTemplates] = useState<NoteTemplateItem[]>([]);
  const [title, setTitle] = useState("");
  const [body, setBody] = useState("");
  const [shared, setShared] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const load = useCallback(() => {
    getStaffNotes(pid).then((r) => setNotes(r.notes)).catch((e) => setError((e as Error).message));
    getNoteTemplates().then((r) => setTemplates(r.templates)).catch(() => undefined);
  }, [pid]);
  useEffect(() => { load(); }, [load]);
  const save = async () => {
    try { await addStaffNote(pid, { title, body, shared_with_patient: shared }); setTitle(""); setBody(""); setShared(false); load(); }
    catch (e) { setError((e as Error).message); }
  };
  const saveAsTemplate = async () => {
    const name = window.prompt("Template name", title);
    if (!name) return;
    try { await createNoteTemplate({ name, title, body, team_shared: true }); load(); } catch (e) { setError((e as Error).message); }
  };
  return (
    <div className="grid gap-4 lg:grid-cols-[1fr_1.2fr]">
      <Card className="space-y-3 p-4">
        <ErrorNote message={error} />
        {templates.length > 0 && (
          <select aria-label="Start from a template" defaultValue="" onChange={(e) => {
            const t = templates.find((x) => x.id === e.target.value); if (t) { setTitle(t.title); setBody(t.body); }
          }} className="w-full rounded-lg border border-silver-200 px-3 py-2 text-sm">
            <option value="" disabled>Start from a template…</option>
            {templates.map((t) => <option key={t.id} value={t.id}>{t.name}{t.category ? ` · ${t.category}` : ""}</option>)}
          </select>
        )}
        <input value={title} onChange={(e) => setTitle(e.target.value)} placeholder="Title" className="w-full rounded-lg border border-silver-200 px-3 py-2 text-sm" />
        <textarea value={body} onChange={(e) => setBody(e.target.value)} rows={7} placeholder="Note" className="w-full rounded-lg border border-silver-200 px-3 py-2 text-sm" />
        <label className="flex items-center gap-2 text-sm text-slate-700"><input type="checkbox" checked={shared} onChange={(e) => setShared(e.target.checked)} /> Share with the patient in their portal</label>
        <div className="flex gap-2">
          <Button onClick={save} disabled={!title || !body}>Save note</Button>
          <Button tone="ghost" onClick={saveAsTemplate} disabled={!title || !body}>Save as team template</Button>
        </div>
      </Card>
      <div className="space-y-3">
        {notes.length === 0 && <Empty title="No notes yet" />}
        {notes.map((n) => (
          <Card key={n.id} className="p-4">
            <div className="flex items-center justify-between gap-2">
              <p className="text-sm font-semibold text-slate-900">{n.title}</p>
              {n.shared_with_patient && <Badge tone="sapphire">Shared</Badge>}
            </div>
            <p className="text-xs text-slate-500">{n.author_name} · {fmtDateTime(n.created_at)}</p>
            <p className="mt-2 whitespace-pre-wrap text-sm text-slate-700">{n.body}</p>
          </Card>
        ))}
      </div>
    </div>
  );
}

function TasksTab({ pid, chart, onChange }: { pid: string; chart: PatientChart; onChange: () => void }) {
  const [title, setTitle] = useState("");
  const [due, setDue] = useState("");
  return (
    <div className="space-y-4">
      <Card className="flex flex-wrap items-center gap-2 p-3">
        <input value={title} onChange={(e) => setTitle(e.target.value)} placeholder="New follow-up, e.g. Call about home cuff technique"
          className="min-w-[260px] flex-1 rounded-lg border border-silver-200 px-3 py-2 text-sm" />
        <input type="date" value={due} onChange={(e) => setDue(e.target.value)} aria-label="Due date" className="rounded-lg border border-silver-200 px-3 py-2 text-sm" />
        <Button disabled={!title} onClick={async () => { await createTask({ title, patient_id: pid, due_on: due || undefined }); setTitle(""); setDue(""); onChange(); }}>
          <Plus className="h-4 w-4" /> Add task
        </Button>
      </Card>
      {chart.tasks.length === 0 && <Empty title="No tasks for this patient" />}
      <Card className="divide-y divide-silver-100">
        {chart.tasks.map((t) => (
          <div key={t.id} className="flex flex-wrap items-center justify-between gap-2 p-4">
            <div>
              <p className={`text-sm font-medium ${t.status === "done" ? "text-slate-400 line-through" : "text-slate-900"}`}>{t.title}</p>
              <p className="text-xs text-slate-500">Due {fmtDay(t.due_on)} · {t.assignee_name}{t.source !== "manual" ? " · from an alert rule" : ""}</p>
            </div>
            {t.status === "open" && <Button tone="secondary" onClick={async () => { await completeTask(t.id); onChange(); }}><ListChecks className="h-4 w-4" /> Done</Button>}
          </div>
        ))}
      </Card>
    </div>
  );
}

function Journal({ chart }: { chart: PatientChart }) {
  if (!chart.journal.length) return <Empty title="No check-ins in the last two weeks" body="Patients can log symptoms and how they feel from their portal." />;
  return (
    <Card className="divide-y divide-silver-100">
      {chart.journal.map((j) => (
        <div key={j.date} className="p-4 text-sm">
          <p className="font-medium text-slate-900">{fmtDay(j.date)}</p>
          <p className="text-xs text-slate-500">Energy {j.energy ?? "—"} · Stress {j.stress ?? "—"}{j.symptoms.length ? ` · Symptoms: ${j.symptoms.join(", ")}` : ""}</p>
          {j.note && <p className="mt-1 text-slate-700">{j.note}</p>}
        </div>
      ))}
    </Card>
  );
}

function TimeTab({ pid, chart, onChange }: { pid: string; chart: PatientChart; onChange: () => void }) {
  const [minutes, setMinutes] = useState(10);
  const [activity, setActivity] = useState("data_review");
  const [note, setNote] = useState("");
  const [error, setError] = useState<string | null>(null);
  return (
    <div className="space-y-4">
      <Card className="flex flex-wrap items-center gap-2 p-3">
        <Clock className="h-4 w-4 text-slate-400" aria-hidden />
        <input type="number" min={1} max={240} value={minutes} onChange={(e) => setMinutes(Number(e.target.value))} aria-label="Minutes" className="w-20 rounded-lg border border-silver-200 px-3 py-2 text-sm" />
        <select value={activity} onChange={(e) => setActivity(e.target.value)} aria-label="Activity" className="rounded-lg border border-silver-200 px-3 py-2 text-sm">
          {Object.entries(ACTIVITY_LABEL).map(([id, label]) => <option key={id} value={id}>{label}</option>)}
        </select>
        <input value={note} onChange={(e) => setNote(e.target.value)} placeholder="Note (optional)" className="min-w-[200px] flex-1 rounded-lg border border-silver-200 px-3 py-2 text-sm" />
        <Button onClick={async () => { try { await logTime(pid, { minutes, activity, note: note || undefined }); setNote(""); onChange(); } catch (e) { setError((e as Error).message); } }}>Log time</Button>
      </Card>
      <ErrorNote message={error} />
      <p className="text-sm text-slate-700"><strong>{chart.time_log.month_minutes} minutes</strong> this month.</p>
      <Card className="divide-y divide-silver-100">
        {chart.time_log.entries.map((t) => (
          <div key={t.id} className="flex justify-between gap-2 p-3 text-sm">
            <span>{fmtDay(t.logged_on)} · {ACTIVITY_LABEL[t.activity] || t.activity}{t.note ? ` · ${t.note}` : ""}</span>
            <span className="tabular-nums text-slate-600">{t.minutes} min · {t.staff_name}</span>
          </div>
        ))}
      </Card>
    </div>
  );
}

function Visits({ chart }: { chart: PatientChart }) {
  if (!chart.visits.length) return <Empty title="No visits in the last 90 days or upcoming" />;
  return (
    <Card className="divide-y divide-silver-100">
      {chart.visits.map((v) => (
        <div key={v.appointment_id} className="flex justify-between gap-2 p-4 text-sm">
          <span className="font-medium text-slate-900">{fmtDateTime(v.start)} · {v.visit_type}</span>
          <span className="text-slate-500">{v.clinician_name} · {v.status}</span>
        </div>
      ))}
    </Card>
  );
}

/** What the patient sees first in their portal, so staff can walk them through it on a call. */
function PatientPreview({ data, onClose }: { data: MyData & { patient_name: string }; onClose: () => void }) {
  const h = data.home;
  return (
    <div role="dialog" aria-modal="true" aria-label="Patient view" className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/40 p-4">
      <div className="max-h-[90vh] w-full max-w-xl overflow-y-auto rounded-2xl bg-surface p-6 shadow-2xl">
        <div className="flex items-center justify-between">
          <p className="text-xs font-semibold uppercase tracking-wide text-slate-500">What {data.patient_name} sees first</p>
          <button type="button" onClick={onClose} aria-label="Close"><X className="h-5 w-5" /></button>
        </div>
        {h.alert_notice && <p className="mt-4 rounded-xl border-2 border-rose-300 bg-rose-50 p-4 text-base text-rose-900">{h.alert_notice}</p>}
        <p className="mt-4 text-lg text-slate-700">Your blood pressure this week</p>
        <p className="text-6xl font-semibold tabular-nums text-slate-900">{h.week_average ? `${h.week_average.systolic}/${h.week_average.diastolic}` : "—"}</p>
        <p className="mt-1 text-lg text-slate-700">Goal: under {h.goal.systolic}/{h.goal.diastolic}. {h.status}</p>
        <p className="mt-4 text-lg font-medium text-slate-900">{h.days_measured} of {h.days_in_week} days done</p>
        <div className="mt-2 flex gap-1.5">{Array.from({ length: h.days_in_week }, (_, i) => <span key={i} className={`h-3 flex-1 rounded-full ${i < h.days_measured ? "bg-emerald-600" : "bg-silver-200"}`} />)}</div>
        <p className="mt-5 text-sm font-semibold uppercase tracking-wide text-slate-500">Next step</p>
        <p className="text-xl text-slate-900">{h.next_step}</p>
        <Button className="mt-6" onClick={onClose}>Close</Button>
      </div>
    </div>
  );
}
