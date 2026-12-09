"use client";

import React, { useCallback, useEffect, useState } from "react";
import Link from "next/link";
import { CheckCircle2, Plus, Trash2 } from "lucide-react";
import {
  acknowledgeRuleAlert, AlertRuleIn, AlertRuleItem, createAlertRule, deleteAlertRule, fmtDay, getAlertRules,
  getRuleAlerts, patientHref, RuleAlertItem, RuleKind, updateAlertRule,
} from "@/lib/herald";
import { Badge, Button, Card, ClinicShell, Empty, ErrorNote } from "@/components/ui/kit";

const KIND_LABEL: Record<RuleKind, string> = {
  above: "is above", below: "is below",
  baseline_above_pct: "is this % above the patient's 21-day baseline", baseline_below_pct: "is this % below the patient's 21-day baseline",
};
const ROLE_LABEL: Record<string, string> = { care_coordinator: "Care coordinators", clinician: "Clinicians", on_call: "On-call staff" };

function describe(r: AlertRuleIn & { unit?: string; metric_label?: string }) {
  const pct = r.kind.startsWith("baseline");
  return `${r.metric_label || r.metric} ${KIND_LABEL[r.kind].replace("this %", `${r.value}%`)}${pct ? "" : ` ${r.value} ${r.unit || ""}`}`
    + `${r.streak_days > 1 ? `, ${r.streak_days} days in a row` : ""}${r.tag ? `, patients tagged ${r.tag}` : ""}`;
}

/** Clinic-defined signals on daily metrics, checked every morning before the 7 AM worklist. */
export default function SignalsPage() {
  const [alerts, setAlerts] = useState<RuleAlertItem[]>([]);
  const [rules, setRules] = useState<AlertRuleItem[]>([]);
  const [library, setLibrary] = useState<AlertRuleIn[]>([]);
  const [metrics, setMetrics] = useState<{ id: string; label: string; unit: string }[]>([]);
  const [draft, setDraft] = useState<AlertRuleIn | null>(null);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async () => {
    try {
      const [a, r] = await Promise.all([getRuleAlerts(), getAlertRules()]);
      setAlerts(a.alerts); setRules(r.rules); setLibrary(r.library); setMetrics(r.metrics); setError(null);
    } catch (e) { setError((e as Error).message); }
  }, []);
  useEffect(() => { load(); }, [load]);
  const act = async (fn: () => Promise<unknown>) => { try { await fn(); await load(); } catch (e) { setError((e as Error).message); } };
  const unit = (id: string) => metrics.find((m) => m.id === id)?.unit;
  const label = (id: string) => metrics.find((m) => m.id === id)?.label;

  return (
    <ClinicShell title="Signals" subtitle="Your clinic's own rules on home and wearable data, checked at 6:30 every morning. Blood pressure alerts stay on the BP Alerts page.">
      <ErrorNote message={error} />
      <div className="grid gap-6 xl:grid-cols-[1.1fr_1fr]">
        <section className="space-y-3">
          <h2 className="text-sm font-semibold uppercase tracking-wide text-slate-600">Open signals ({alerts.length})</h2>
          {alerts.length === 0 && <Empty title="No open signals" body="When a rule matches a patient, it shows here and in your notifications." />}
          {alerts.map((a) => (
            <Card key={a.id} className="flex flex-wrap items-start justify-between gap-3 border-l-4 border-l-amber-400 p-4">
              <div>
                <Link href={patientHref(a.patient_id)} className="text-base font-semibold text-slate-900 hover:underline">{a.patient_name}</Link>
                <p className="text-sm text-slate-700">{a.rule_name}: {a.detail}</p>
                <p className="text-xs text-slate-500">{fmtDay(a.on_date)}</p>
              </div>
              <Button tone="secondary" onClick={() => act(() => acknowledgeRuleAlert(a.id))}><CheckCircle2 className="h-4 w-4" /> Mark reviewed</Button>
            </Card>
          ))}
        </section>

        <section className="space-y-3">
          <h2 className="text-sm font-semibold uppercase tracking-wide text-slate-600">Clinic rules</h2>
          {rules.length === 0 && <p className="text-sm text-slate-600">No rules yet. Start from a suggestion below; clinic admins can add and change rules.</p>}
          {rules.map((r) => (
            <Card key={r.id} className="flex items-start justify-between gap-3 p-4">
              <div>
                <p className="text-sm font-semibold text-slate-900">{r.name} {!r.enabled && <Badge>Paused</Badge>}</p>
                <p className="text-sm text-slate-600">{describe(r)}</p>
                <p className="text-xs text-slate-500">Notifies {ROLE_LABEL[r.notify_role || "care_coordinator"]}{r.create_task ? " and adds a task for the patient's clinician" : ""}</p>
              </div>
              <div className="flex gap-1">
                <Button tone="ghost" onClick={() => act(() => updateAlertRule(r.id, { ...r, enabled: !r.enabled }))}>{r.enabled ? "Pause" : "Resume"}</Button>
                <Button tone="ghost" onClick={() => act(() => deleteAlertRule(r.id))} className="text-rose-700"><Trash2 className="h-4 w-4" /></Button>
              </div>
            </Card>
          ))}

          <Card className="space-y-3 p-4">
            <h3 className="text-sm font-semibold text-slate-900">Add a rule</h3>
            <div className="flex flex-wrap gap-1.5">
              {library.filter((l) => !rules.some((r) => r.name === l.name)).map((l) => (
                <button key={l.name} type="button" onClick={() => setDraft({ ...l, notify_role: "care_coordinator", create_task: false })}
                  className="rounded-full border border-silver-200 px-2.5 py-1 text-xs font-medium text-slate-700 hover:border-sapphire-600">
                  <Plus className="mr-1 inline h-3 w-3" />{l.name}
                </button>
              ))}
              <button type="button" onClick={() => setDraft({ name: "", metric: "resting_hr", kind: "above", value: 90, streak_days: 1, notify_role: "care_coordinator" })}
                className="rounded-full border border-dashed border-silver-300 px-2.5 py-1 text-xs text-slate-600">Custom rule</button>
            </div>
            {draft && (
              <div className="space-y-2 rounded-lg border border-silver-200 p-3 text-sm">
                <input value={draft.name} onChange={(e) => setDraft({ ...draft, name: e.target.value })} placeholder="Rule name" className="w-full rounded-lg border border-silver-200 px-3 py-2" />
                <div className="flex flex-wrap items-center gap-2">
                  <span>When</span>
                  <select value={draft.metric} onChange={(e) => setDraft({ ...draft, metric: e.target.value })} className="rounded-lg border border-silver-200 px-2 py-1.5">
                    {metrics.map((m) => <option key={m.id} value={m.id}>{m.label}</option>)}
                  </select>
                  <select value={draft.kind} onChange={(e) => setDraft({ ...draft, kind: e.target.value as RuleKind })} className="rounded-lg border border-silver-200 px-2 py-1.5">
                    {Object.entries(KIND_LABEL).map(([k, v]) => <option key={k} value={k}>{v.replace(" this %", " by %")}</option>)}
                  </select>
                  <input type="number" value={draft.value} onChange={(e) => setDraft({ ...draft, value: Number(e.target.value) })} className="w-24 rounded-lg border border-silver-200 px-2 py-1.5" aria-label="Value" />
                  <span>{draft.kind.startsWith("baseline") ? "%" : unit(draft.metric)}</span>
                  <span>for</span>
                  <input type="number" min={1} max={14} value={draft.streak_days} onChange={(e) => setDraft({ ...draft, streak_days: Number(e.target.value) })} className="w-16 rounded-lg border border-silver-200 px-2 py-1.5" aria-label="Days in a row" />
                  <span>day(s) in a row</span>
                </div>
                <div className="flex flex-wrap items-center gap-2">
                  <span>Only patients tagged</span>
                  <input value={draft.tag || ""} onChange={(e) => setDraft({ ...draft, tag: e.target.value || null })} placeholder="(everyone)" className="w-36 rounded-lg border border-silver-200 px-2 py-1.5" />
                  <span>· Notify</span>
                  <select value={draft.notify_role} onChange={(e) => setDraft({ ...draft, notify_role: e.target.value as AlertRuleIn["notify_role"] })} className="rounded-lg border border-silver-200 px-2 py-1.5">
                    {Object.entries(ROLE_LABEL).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
                  </select>
                </div>
                <label className="flex items-center gap-2"><input type="checkbox" checked={Boolean(draft.create_task)} onChange={(e) => setDraft({ ...draft, create_task: e.target.checked })} /> Also add a follow-up task</label>
                <p className="text-xs text-slate-500">Preview: {describe({ ...draft, unit: unit(draft.metric), metric_label: label(draft.metric) })}.</p>
                <div className="flex gap-2">
                  <Button disabled={!draft.name} onClick={() => act(async () => { await createAlertRule(draft); setDraft(null); })}>Save rule</Button>
                  <Button tone="ghost" onClick={() => setDraft(null)}>Cancel</Button>
                </div>
              </div>
            )}
          </Card>
          <p className="text-xs text-slate-500">Signals flag data for review; they are not a diagnosis. HRV and recovery scores are best used as background context, not on their own.</p>
        </section>
      </div>
    </ClinicShell>
  );
}
