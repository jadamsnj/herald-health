"use client";

import React, { useEffect, useMemo, useState } from "react";
import Link from "next/link";
import { BellRing, Columns3, ListChecks, MessageSquare, Search, Stethoscope } from "lucide-react";
import { fmtDateTime, fmtMetric, getRoster, getTags, patientHref, RosterRow } from "@/lib/herald";
import { Badge, Card, ClinicShell, Empty, ErrorNote, bpTone } from "@/components/ui/kit";

type ColumnId = "bp7" | "trend" | "overdue" | "adherence" | "rhr" | "weight" | "steps" | "sleep" | "hrv" | "last_data" | "next_visit";
const arrow = (t: RosterRow["bp_trend"]) => t === "up" ? "↑ rising" : t === "down" ? "↓ falling" : t === "flat" ? "→ steady" : "—";
const signed = (v: number | null, unit = "") => v == null ? "—" : `${v > 0 ? "+" : ""}${v}${unit}`;
// Order follows the preventive-metrics research: first-screen metrics, then one tap away, then background.
const COLUMNS: { id: ColumnId; label: string; render: (r: RosterRow) => React.ReactNode }[] = [
  { id: "bp7", label: "Home BP, 7 days (goal <130/80)", render: (r) => r.bp_7d
      ? <Badge tone={r.bp_at_target ? "emerald" : bpTone(r.bp_7d.systolic, r.bp_7d.diastolic)}>{r.bp_7d.systolic}/{r.bp_7d.diastolic ?? "—"} · {r.bp_7d.days} of 7 days</Badge>
      : <Badge tone="amber">{r.days_since_reading == null ? "No readings yet" : `No readings for ${r.days_since_reading} days`}</Badge> },
  { id: "trend", label: "BP trend (21 days)", render: (r) => <span title={r.bp_trend_per_week != null ? `${signed(r.bp_trend_per_week)} mmHg a week; day-to-day spread ±${r.bp_variability_sd ?? "—"}` : undefined}>
      {arrow(r.bp_trend)}{r.bp_variability_sd != null && <span className="ml-1 text-[11px] text-slate-500">±{r.bp_variability_sd}</span>}</span> },
  { id: "overdue", label: "Follow-up", render: (r) => r.followups_overdue ? <Badge tone="rose">{r.followup_overdue_days} days overdue</Badge> : r.open_tasks ? `${r.open_tasks} open` : "—" },
  { id: "adherence", label: "Reading days (30)", render: (r) => `${r.reading_days_30} of 30` },
  { id: "rhr", label: "Resting HR vs baseline", render: (r) => r.resting_hr == null ? "—" : <>{fmtMetric(r.resting_hr)} <span className="text-[11px] text-slate-500">{signed(r.resting_hr_vs_baseline_pct, "%")}</span></> },
  { id: "weight", label: "Weight change 30 / 90 d", render: (r) => r.weight == null ? "—" : `${signed(r.weight_change_30d)} / ${signed(r.weight_change_90d)}` },
  { id: "steps", label: "Steps, 7-day avg (goal 7,000)", render: (r) => r.steps_7d == null ? "—" : <span className={r.steps_7d >= r.steps_target ? "text-emerald-700" : ""}>{Math.round(r.steps_7d).toLocaleString()}</span> },
  { id: "sleep", label: "Sleep", render: (r) => fmtMetric(r.sleep_minutes, "min") },
  { id: "hrv", label: "HRV (background)", render: (r) => fmtMetric(r.hrv) },
  { id: "last_data", label: "Last data", render: (r) => r.last_data_at ? fmtDateTime(r.last_data_at) : <Badge tone="amber">Never synced</Badge> },
  { id: "next_visit", label: "Next visit", render: (r) => r.next_visit ? fmtDateTime(r.next_visit) : "—" },
];
const DEFAULT_COLUMNS: ColumnId[] = ["bp7", "trend", "overdue", "adherence", "rhr", "weight", "steps", "last_data"];
const ACTION_TONE: Record<string, string> = { "Call": "bg-rose-600 text-white", "Book visit": "bg-sapphire-700 text-white",
  "Confirm reading": "bg-amber-500 text-white", "Reply": "bg-sapphire-700 text-white" };
function actionHref(r: RosterRow) {
  if (r.next_action === "Reply" || r.next_action === "Remind to measure") return `/inbox?patient=${encodeURIComponent(r.patient_id)}`;
  if (r.next_action === "Close follow-up") return `${patientHref(r.patient_id)}&tab=tasks`;
  if (r.next_action === "Call") return `/alerts?patient=${encodeURIComponent(r.patient_id)}`;
  return patientHref(r.patient_id);
}
const STORAGE_KEY = "herald.roster.columns.v2";

/** Every patient in the clinic on one screen: home BP first, then recovery metrics, with what needs attention. */
export default function PatientsPage() {
  const [rows, setRows] = useState<RosterRow[]>([]);
  const [tags, setTags] = useState<{ tag: string; patients: number }[]>([]);
  const [tag, setTag] = useState<string | null>(null);
  const [query, setQuery] = useState("");
  const [onlyAttention, setOnlyAttention] = useState(false);
  const [columns, setColumns] = useState<ColumnId[]>(DEFAULT_COLUMNS);
  const [picker, setPicker] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [loaded, setLoaded] = useState(false);

  useEffect(() => {
    try { const saved = JSON.parse(localStorage.getItem(STORAGE_KEY) || "null"); if (Array.isArray(saved)) setColumns(saved); } catch { /* keep defaults */ }
    setTag(new URLSearchParams(window.location.search).get("tag"));
    getTags().then((r) => setTags(r.tags)).catch(() => undefined);
  }, []);
  useEffect(() => {
    getRoster(tag || undefined).then((r) => { setRows(r.patients); setError(null); }).catch((e) => setError((e as Error).message)).finally(() => setLoaded(true));
  }, [tag]);

  const toggleColumn = (id: ColumnId) => {
    const next = columns.includes(id) ? columns.filter((c) => c !== id) : COLUMNS.map((c) => c.id).filter((c) => c === id || columns.includes(c));
    setColumns(next);
    localStorage.setItem(STORAGE_KEY, JSON.stringify(next));
  };

  const visible = useMemo(() => rows.filter((r) =>
    (!query || r.name.toLowerCase().includes(query.toLowerCase()) || r.tags.some((t) => t.toLowerCase().includes(query.toLowerCase())))
    && (!onlyAttention || Boolean(r.next_action))
  ), [rows, query, onlyAttention]);
  const needsAttention = rows.filter((r) => r.next_action).length;
  const shown = COLUMNS.filter((c) => columns.includes(c.id));

  return (
    <ClinicShell title="Patients" subtitle={`${rows.length} patients · ${needsAttention} with a next step today, most urgent first. Select a name to open the chart.`}>
      <ErrorNote message={error} />
      <Card className="mb-4 flex flex-wrap items-center gap-3 p-3">
        <label className="flex min-w-[240px] flex-1 items-center gap-2 rounded-lg border border-silver-200 px-3 py-2">
          <Search className="h-4 w-4 text-slate-400" aria-hidden />
          <input value={query} onChange={(e) => setQuery(e.target.value)} placeholder="Search by name or tag"
            aria-label="Search patients" className="w-full bg-transparent text-sm focus:outline-none" />
        </label>
        <label className="flex items-center gap-2 text-sm text-slate-700">
          <input type="checkbox" checked={onlyAttention} onChange={(e) => setOnlyAttention(e.target.checked)} /> Needs attention only
        </label>
        <div className="relative">
          <button type="button" onClick={() => setPicker((v) => !v)} className="inline-flex items-center gap-1.5 rounded-lg border border-silver-200 px-3 py-2 text-sm text-slate-700 hover:bg-silver-100">
            <Columns3 className="h-4 w-4" /> Columns
          </button>
          {picker && (
            <div className="absolute right-0 z-20 mt-2 w-56 space-y-1 rounded-xl border border-silver-200 bg-surface p-3 shadow-xl">
              {COLUMNS.map((c) => (
                <label key={c.id} className="flex items-center gap-2 text-sm text-slate-700">
                  <input type="checkbox" checked={columns.includes(c.id)} onChange={() => toggleColumn(c.id)} /> {c.label}
                </label>
              ))}
            </div>
          )}
        </div>
        {tags.length > 0 && (
          <div className="flex w-full flex-wrap gap-1.5" aria-label="Filter by tag">
            <button type="button" onClick={() => setTag(null)} className={`rounded-full border px-2.5 py-1 text-xs font-medium ${!tag ? "border-sapphire-600 bg-sapphire-50 text-sapphire-800" : "border-silver-200 text-slate-600"}`}>All</button>
            {tags.map((t) => (
              <button key={t.tag} type="button" onClick={() => setTag(t.tag)}
                className={`rounded-full border px-2.5 py-1 text-xs font-medium ${tag === t.tag ? "border-sapphire-600 bg-sapphire-50 text-sapphire-800" : "border-silver-200 text-slate-600"}`}>
                {t.tag} · {t.patients}
              </button>
            ))}
          </div>
        )}
      </Card>
      {loaded && visible.length === 0 && !error && <Empty title="No patients match" body="Clear the search or tag filter." />}
      {visible.length > 0 && (
        <Card className="overflow-x-auto">
          <table className="w-full min-w-[900px] text-left text-sm">
            <thead className="border-b border-silver-200 text-[11px] uppercase tracking-wide text-slate-500">
              <tr>
                <th className="px-4 py-3 font-semibold">Patient</th>
                {shown.map((c) => <th key={c.id} className="px-3 py-3 font-semibold">{c.label}</th>)}
                <th className="px-3 py-3 font-semibold">Flags</th>
                <th className="px-3 py-3 font-semibold">Next step</th>
              </tr>
            </thead>
            <tbody>
              {visible.map((r) => (
                <tr key={r.patient_id} className="border-b border-silver-100 hover:bg-sapphire-50/40">
                  <td className="px-4 py-3">
                    <Link href={patientHref(r.patient_id)} className="font-medium text-slate-900 hover:text-sapphire-700 hover:underline">{r.name}</Link>
                    <div className="mt-0.5 flex flex-wrap items-center gap-1 text-xs text-slate-500">
                      <span>{r.age}</span>
                      {r.tags.map((t) => <span key={t} className="rounded bg-silver-100 px-1.5 py-0.5 text-[10px] text-slate-600">{t}</span>)}
                    </div>
                  </td>
                  {shown.map((c) => <td key={c.id} className="px-3 py-3 tabular-nums text-slate-700">{c.render(r)}</td>)}
                  <td className="px-3 py-3">
                    <div className="flex flex-wrap gap-1.5">
                      {r.open_alerts > 0 && <Link href={`/alerts?patient=${r.patient_id}`}><Badge tone="rose"><BellRing className="h-3 w-3" /> {r.open_alerts}</Badge></Link>}
                      {r.unread_messages > 0 && <Link href={`/inbox?patient=${r.patient_id}`}><Badge tone="sapphire"><MessageSquare className="h-3 w-3" /> {r.unread_messages}</Badge></Link>}
                      {r.open_tasks > 0 && <Link href={`${patientHref(r.patient_id)}&tab=tasks`}><Badge tone="amber"><ListChecks className="h-3 w-3" /> {r.open_tasks}</Badge></Link>}
                      {r.needs_treatment_decision && <Link href={`${patientHref(r.patient_id)}&tab=next`} title="Home BP above goal 14+ days with no treatment change or documented reason in 28 days"><Badge tone="amber"><Stethoscope className="h-3 w-3" /> Above goal 14+ days, no change</Badge></Link>}
                      {r.open_alerts + r.unread_messages + r.open_tasks === 0 && !r.needs_treatment_decision && <span className="text-xs text-slate-400">None</span>}
                    </div>
                  </td>
                  <td className="px-3 py-3">
                    {r.next_action ? (
                      <Link href={actionHref(r)} title={r.next_action_why}
                        className={`inline-flex whitespace-nowrap rounded-lg px-3 py-1.5 text-xs font-semibold shadow-sm ${ACTION_TONE[r.next_action] || "border border-silver-200 bg-surface text-slate-700"}`}>
                        {r.next_action}
                      </Link>
                    ) : <span className="text-xs text-emerald-700">On track</span>}
                    <p className="mt-1 max-w-[220px] text-[11px] leading-snug text-slate-500">{r.next_action_why}</p>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </Card>
      )}
    </ClinicShell>
  );
}
