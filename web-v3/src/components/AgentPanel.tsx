"use client";

import React, { useCallback, useEffect, useState } from "react";
import Link from "next/link";
import { BookOpen, Check, ClipboardList, FileText, Pill, RefreshCw, Sparkles, X } from "lucide-react";
import {
  activateProtocol, createProtocol, getProtocols, Guideline, Protocol, uploadProtocolDocument,
  AgentCitation, AgentSuggestion, approveSuggestion, dismissSuggestion, fmtDateTime, fmtDay, getPatientAgent, getTreatmentEvents,
  patientHref, recordTreatment, runAgent, TreatmentKind,
} from "@/lib/herald";
import { Badge, Button, Card, Empty, ErrorNote } from "@/components/ui/kit";

const input = "rounded-lg border border-silver-200 bg-surface px-2.5 py-1.5 text-sm focus:border-sapphire-600 focus:outline-none";
export const DRAFT_LABEL: Record<AgentSuggestion["draft_kind"], string> = {
  clinic_note: "Clinician note (not shared with the patient)", visit_agenda: "Visit agenda item", patient_message: "Message to the patient",
};
const DRAFT_ACTION: Record<AgentSuggestion["draft_kind"], string> = {
  clinic_note: "Approve and file note", visit_agenda: "Approve and add to visit", patient_message: "Approve and send",
};
export const TREATMENT_LABEL: Record<TreatmentKind, string> = {
  med_list: "Medication list", med_start: "Started medicine", med_change: "Changed medicine", med_stop: "Stopped medicine",
  no_change_reason: "No change, with reason",
};
const KIND_ICON: Record<AgentCitation["kind"], React.ReactNode> = {
  reading: <span aria-hidden>📈</span>, record: <Pill className="h-3 w-3" />, assessment: <ClipboardList className="h-3 w-3" />,
  lab: <span aria-hidden>🧪</span>, protocol: <FileText className="h-3 w-3" />, guideline: <BookOpen className="h-3 w-3" />,
};

/** One suggestion, in the order a clinician reads it: what changed, why, what the clinic's protocol allows, the draft. */
export function SuggestionCard({ s, canApprove, onDone, showPatient = false }: {
  s: AgentSuggestion; canApprove: boolean; onDone: () => void; showPatient?: boolean;
}) {
  const [text, setText] = useState(s.final_text || s.draft_text);
  const [dismissing, setDismissing] = useState(false);
  const [reason, setReason] = useState("");
  const [treatment, setTreatment] = useState<{ kind: TreatmentKind; detail: string } | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  useEffect(() => setText(s.final_text || s.draft_text), [s]);
  const pending = s.status === "pending";
  const supports = s.citations.filter((c) => c.strength === "supports");
  const related = s.citations.filter((c) => c.strength === "related");
  const act = async (fn: () => Promise<unknown>) => {
    setBusy(true);
    try { await fn(); setError(null); onDone(); } catch (e) { setError((e as Error).message); } finally { setBusy(false); }
  };
  return (
    <Card className="overflow-hidden">
      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-silver-200 bg-canvas px-4 py-2.5">
        <div className="flex flex-wrap items-center gap-2">
          {showPatient && s.patient_name && <Link href={`${patientHref(s.patient_id)}&tab=next`} className="font-semibold text-sapphire-700 hover:underline">{s.patient_name}</Link>}
          <Badge tone={s.situation.startsWith("above") ? "amber" : s.situation === "thin_data" || s.situation === "missing_medications" ? "slate" : "emerald"}>{s.situation_label}</Badge>
          {s.next_step.protocol_version && <Badge tone="sapphire">Protocol v{s.next_step.protocol_version}{s.next_step.step_id ? `, step ${s.next_step.step_id}` : ""}</Badge>}
        </div>
        <span className="text-xs text-slate-500">
          {fmtDateTime(s.created_at)} · {s.trigger === "morning" ? "morning review" : "run by staff"} · {s.generator === "bedrock" ? "worded by Claude, grounding checked" : "rule-written"}
        </span>
      </div>
      <div className="space-y-3 px-4 py-3 text-sm">
        <section>
          <h3 className="text-xs font-semibold uppercase tracking-wide text-slate-500">What changed</h3>
          <p className="text-slate-900">{s.what_changed}</p>
        </section>
        <section>
          <h3 className="text-xs font-semibold uppercase tracking-wide text-slate-500">Why it may have changed</h3>
          {s.why.length ? (
            <ul className="list-disc space-y-0.5 pl-5 text-slate-800">
              {s.why.map((w, i) => <li key={i}>{w.text} <sup className="text-sapphire-700">[{w.citation.id}]</sup></li>)}
            </ul>
          ) : <p className="text-slate-600">Nothing else changed in wearables, weight, questionnaires or labs.</p>}
        </section>
        <section className="rounded-lg border border-sapphire-100 bg-sapphire-50/60 p-3">
          <h3 className="text-xs font-semibold uppercase tracking-wide text-sapphire-800">Next step from your clinic&apos;s protocol</h3>
          <p className="font-medium text-slate-900">{s.next_step.text}</p>
          {s.next_step.options.length > 0 && <p className="mt-1 text-slate-700">Options in the protocol: {s.next_step.options.join("; ")}.</p>}
          {!s.next_step.step_id && s.situation.startsWith("above") && (
            <p className="mt-1 text-xs text-slate-600">An admin can add the clinic&apos;s protocol under <Link className="text-sapphire-700 underline" href="/admin?tab=protocol">Admin, Protocol</Link>.</p>
          )}
        </section>
        <section>
          <h3 className="mb-1 text-xs font-semibold uppercase tracking-wide text-slate-500">Sources</h3>
          <ul className="space-y-1">
            {[...supports, ...related].map((c) => (
              <li key={c.id} className="flex flex-wrap items-start gap-1.5 text-xs text-slate-700">
                <span className="font-mono text-sapphire-700">[{c.id}]</span>
                <Badge tone={c.strength === "supports" ? "emerald" : "slate"}>{c.strength === "supports" ? "Supports this" : "Related background"}</Badge>
                <span className="inline-flex items-center gap-1 font-medium">{KIND_ICON[c.kind]} {c.label}</span>
                {c.detail && <span className="text-slate-500">· {c.detail}</span>}
              </li>
            ))}
          </ul>
        </section>
        <section>
          <h3 className="mb-1 text-xs font-semibold uppercase tracking-wide text-slate-500">
            Draft: {DRAFT_LABEL[s.draft_kind]}{s.draft_kind === "patient_message" && s.language === "es" ? " (Spanish)" : ""}
          </h3>
          {pending ? (
            <textarea className={`${input} h-36 w-full font-[inherit]`} value={text} onChange={(e) => setText(e.target.value)} aria-label="Draft text" />
          ) : <p className="whitespace-pre-wrap rounded-lg bg-canvas p-3 text-slate-800">{s.final_text || s.draft_text}</p>}
        </section>
        {s.status === "approved" && <p className="text-xs text-emerald-700">Approved by {s.decided_by_name} {s.decided_at ? fmtDateTime(s.decided_at) : ""}{s.edited ? ", edited before approval" : ", unedited"}.</p>}
        {s.status === "dismissed" && <p className="text-xs text-slate-500">Dismissed by {s.decided_by_name}: {s.dismiss_reason}</p>}
        <ErrorNote message={error} />
        {pending && (
          <div className="space-y-2 border-t border-silver-100 pt-3">
            {treatment ? (
              <div className="flex flex-wrap items-center gap-2">
                <select className={input} value={treatment.kind} onChange={(e) => setTreatment({ ...treatment, kind: e.target.value as TreatmentKind })} aria-label="Treatment decision">
                  {(["med_start", "med_change", "med_stop", "no_change_reason"] as TreatmentKind[]).map((k) => <option key={k} value={k}>{TREATMENT_LABEL[k]}</option>)}
                </select>
                <input className={`${input} min-w-[220px] flex-1`} value={treatment.detail} placeholder="What was decided" onChange={(e) => setTreatment({ ...treatment, detail: e.target.value })} />
                <button type="button" className="text-xs text-slate-500 underline" onClick={() => setTreatment(null)}>Don&apos;t record</button>
              </div>
            ) : canApprove && s.draft_kind !== "patient_message" && (
              <button type="button" className="text-xs font-medium text-sapphire-700 underline" onClick={() => setTreatment({ kind: "med_change", detail: "" })}>Also record the treatment decision</button>
            )}
            <div className="flex flex-wrap items-center gap-2">
              {canApprove ? (
                <Button disabled={busy || !text.trim() || Boolean(treatment && !treatment.detail.trim())}
                  onClick={() => act(() => approveSuggestion(s.id, text, treatment || undefined))}><Check className="h-4 w-4" /> {DRAFT_ACTION[s.draft_kind]}</Button>
              ) : <span className="text-xs text-slate-500">A clinic admin approves drafts. You can edit or dismiss.</span>}
              {dismissing ? (
                <>
                  <input className={`${input} min-w-[200px]`} value={reason} onChange={(e) => setReason(e.target.value)} placeholder="Reason (e.g. handled at visit)" />
                  <Button tone="secondary" disabled={busy || !reason.trim()} onClick={() => act(() => dismissSuggestion(s.id, reason))}>Dismiss</Button>
                </>
              ) : <Button tone="secondary" onClick={() => setDismissing(true)}><X className="h-4 w-4" /> Dismiss</Button>}
            </div>
          </div>
        )}
      </div>
    </Card>
  );
}

/** Chart tab: the latest suggestion for this patient, a re-run button, the treatment record and past decisions. */
export function NextStepTab({ pid }: { pid: string }) {
  const [data, setData] = useState<{ suggestions: AgentSuggestion[]; can_approve: boolean } | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const load = useCallback(() => getPatientAgent(pid).then(setData).catch((e) => setError((e as Error).message)), [pid]);
  useEffect(() => { load(); }, [load]);
  const run = async () => {
    setBusy(true);
    try { await runAgent(pid); await load(); setError(null); } catch (e) { setError((e as Error).message); } finally { setBusy(false); }
  };
  const current = data?.suggestions.find((s) => s.status === "pending");
  const history = data?.suggestions.filter((s) => s.status === "approved" || s.status === "dismissed") || [];
  return (
    <div className="grid gap-4 lg:grid-cols-[2fr_1fr]">
      <div className="space-y-4">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <p className="max-w-xl text-sm text-slate-600">
            <Sparkles className="mr-1 inline h-4 w-4 text-sapphire-700" aria-hidden />
            Herald reads this patient&apos;s readings and record, applies your clinic&apos;s protocol, and drafts the next step. Nothing is sent or filed until an admin approves.
          </p>
          <Button tone="secondary" disabled={busy} onClick={run}><RefreshCw className={`h-4 w-4 ${busy ? "animate-spin" : ""}`} /> Review now</Button>
        </div>
        <ErrorNote message={error} />
        {!data ? null : current ? <SuggestionCard s={current} canApprove={data.can_approve} onDone={load} />
          : <Empty title="No open suggestion" body="Herald reviews patients each morning and drafts a step when home BP is above goal for 14 days or readings are too few. Select Review now to run it today." />}
        {history.length > 0 && (
          <Card className="p-4">
            <h2 className="mb-2 text-sm font-semibold text-slate-900">Past decisions</h2>
            <ul className="divide-y divide-silver-100 text-sm">
              {history.map((s) => (
                <li key={s.id} className="py-2">
                  <p className="text-slate-800">{s.status === "approved" ? "Approved" : "Dismissed"} · {s.situation_label} · {s.decided_by_name} · {s.decided_at ? fmtDay(s.decided_at) : ""}{s.edited ? " · edited" : ""}</p>
                  <p className="line-clamp-2 text-xs text-slate-500">{s.final_text || s.dismiss_reason}</p>
                </li>
              ))}
            </ul>
          </Card>
        )}
      </div>
      <TreatmentCard pid={pid} onSaved={load} />
    </div>
  );
}

function TreatmentCard({ pid, onSaved }: { pid: string; onSaved: () => void }) {
  const [events, setEvents] = useState<{ id: string; kind: TreatmentKind; on_date: string; detail: string; source: string }[]>([]);
  const [kind, setKind] = useState<TreatmentKind>("med_list");
  const [detail, setDetail] = useState("");
  const [error, setError] = useState<string | null>(null);
  const load = useCallback(() => getTreatmentEvents(pid).then((r) => setEvents(r.events)).catch(() => {}), [pid]);
  useEffect(() => { load(); }, [load]);
  const save = async () => {
    try { await recordTreatment(pid, kind, detail); setDetail(""); setError(null); load(); onSaved(); } catch (e) { setError((e as Error).message); }
  };
  return (
    <Card className="h-fit space-y-3 p-4">
      <h2 className="text-sm font-semibold text-slate-900">Medicines and decisions</h2>
      <p className="text-xs text-slate-600">The agent needs a current medication list (or &quot;none&quot;). Recording a change or a reason not to change clears the &quot;above goal, no change&quot; flag.</p>
      <div className="space-y-2">
        <select className={`${input} w-full`} value={kind} onChange={(e) => setKind(e.target.value as TreatmentKind)} aria-label="Kind">
          {(Object.keys(TREATMENT_LABEL) as TreatmentKind[]).map((k) => <option key={k} value={k}>{TREATMENT_LABEL[k]}</option>)}
        </select>
        <input className={`${input} w-full`} value={detail} onChange={(e) => setDetail(e.target.value)}
          placeholder={kind === "med_list" ? "e.g. lisinopril 10 mg daily, or none" : "What and why"} />
        <Button disabled={!detail.trim()} onClick={save}>Record</Button>
        <ErrorNote message={error} />
      </div>
      {events.length > 0 && (
        <ul className="divide-y divide-silver-100 text-sm">
          {events.map((e) => (
            <li key={e.id} className="py-1.5">
              <span className="font-medium text-slate-800">{TREATMENT_LABEL[e.kind]}</span> <span className="text-xs text-slate-500">{fmtDay(e.on_date)}</span>
              <p className="text-slate-600">{e.detail}</p>
            </li>
          ))}
        </ul>
      )}
    </Card>
  );
}

// ---------- admin: the clinic's own protocol ----------

const CONDITION_ORDER = ["above_target_no_meds", "above_target_on_meds", "above_target_low_adherence", "rising_toward_target", "at_target"];
type StepDraft = { id: string; when: string; do: string; options: string; draft: AgentSuggestion["draft_kind"]; cites: string[] };

export function ProtocolAdmin() {
  const [data, setData] = useState<Awaited<ReturnType<typeof getProtocols>> | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [editing, setEditing] = useState(false);
  const load = useCallback(() => {
    getProtocols().then(setData).catch((e) => setError((e as Error).message));
  }, []);
  useEffect(() => { load(); }, [load]);
  if (!data) return <ErrorNote message={error} />;
  const active = data.protocols.find((p) => p.status === "active");
  return (
    <div className="space-y-4">
      <ErrorNote message={error} />
      <Card className="p-4 text-sm text-slate-700">
        <p><strong>Your clinic&apos;s BP protocol drives the agent&apos;s next steps.</strong> Herald ships no default medication plan. Each step says when it applies,
          what your clinic does, and the options it allows. The agent quotes your step word for word; it never adds medicines or doses.
          Thin data (fewer valid days than you set) and a missing medication list always lead to &quot;collect data&quot; instead.</p>
        <p className="mt-2 text-xs text-slate-500">Saving creates a new version as a draft. Activate it to use it. Every suggestion records the version it applied.</p>
      </Card>
      {data.protocols.length === 0 && !editing && <Empty title="No protocol yet" body="Add your clinic's steps so the agent can suggest them. Until then it explains what changed and asks the clinician to decide." />}
      {data.protocols.map((p) => (
        <Card key={p.id} className="p-4">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div className="flex items-center gap-2">
              <h3 className="font-semibold text-slate-900">{p.name}</h3>
              <Badge tone={p.status === "active" ? "emerald" : p.status === "draft" ? "amber" : "slate"}>v{p.version} · {p.status}</Badge>
            </div>
            <div className="flex flex-wrap items-center gap-2 text-xs text-slate-500">
              <span>Added by {p.created_by_name} {fmtDay(p.created_at)}</span>
              {p.document && <a className="text-sapphire-700 underline" href={`/api/v1/doctor/protocols/${p.id}/document`} target="_blank" rel="noreferrer">{p.document.filename}</a>}
              {data.can_edit && p.status !== "active" && <Button tone="secondary" onClick={async () => {
                try { await activateProtocol(p.id); load(); } catch (e) { setError((e as Error).message); }
              }}>Activate</Button>}
              {data.can_edit && <label className="cursor-pointer text-sapphire-700 underline">Attach PDF
                <input type="file" accept="application/pdf" className="sr-only" onChange={async (e) => {
                  const f = e.target.files?.[0]; if (!f) return;
                  try { await uploadProtocolDocument(p.id, f); load(); } catch (err) { setError((err as Error).message); }
                }} /></label>}
            </div>
          </div>
          {p.status !== "retired" && (
            <ol className="mt-3 space-y-2 text-sm">
              {p.rules.steps.map((s) => (
                <li key={s.id} className="rounded-lg border border-silver-200 p-3">
                  <p className="text-xs font-semibold uppercase tracking-wide text-slate-500">Step {s.id} · {data.conditions[s.when]}</p>
                  <p className="text-slate-900">{s.do}</p>
                  {s.options.length > 0 && <p className="text-slate-600">Options: {s.options.join("; ")}</p>}
                  <p className="text-xs text-slate-500">Draft: {DRAFT_LABEL[s.draft]}{s.cites.length ? ` · cites ${s.cites.join(", ")}` : ""}</p>
                </li>
              ))}
            </ol>
          )}
          {p.status !== "retired" && <p className="mt-2 text-xs text-slate-500">Needs {p.rules.min_valid_days} days with readings in 14 · recheck after {p.rules.recheck_days} days</p>}
        </Card>
      ))}
      {data.can_edit && (editing
        ? <ProtocolEditor conditions={data.conditions} guidelines={data.guidelines} base={active} onSaved={() => { setEditing(false); load(); }} onCancel={() => setEditing(false)} />
        : <Button onClick={() => setEditing(true)}>{active ? "New version" : "Add protocol"}</Button>)}
    </div>
  );
}

function ProtocolEditor({ conditions, guidelines, base, onSaved, onCancel }: {
  conditions: Record<string, string>; guidelines: Guideline[];
  base?: Protocol; onSaved: () => void; onCancel: () => void;
}) {
  const [name, setName] = useState(base?.name || "Hypertension protocol");
  const [minDays, setMinDays] = useState(base?.rules.min_valid_days ?? 6);
  const [recheck, setRecheck] = useState(base?.rules.recheck_days ?? 28);
  const [steps, setSteps] = useState<StepDraft[]>(base ? base.rules.steps.map((s) => ({ ...s, options: s.options.join("; ") }))
    : [{ id: "1", when: "above_target_no_meds", do: "", options: "", draft: "clinic_note", cites: [] }]);
  const [error, setError] = useState<string | null>(null);
  const set = (i: number, patch: Partial<StepDraft>) => setSteps(steps.map((s, j) => (j === i ? { ...s, ...patch } : s)));
  const save = async () => {
    try {
      await createProtocol({ name, min_valid_days: minDays, recheck_days: recheck, steps: steps.map((s) => ({
        ...s, options: s.options.split(";").map((o) => o.trim()).filter(Boolean) })) });
      onSaved();
    } catch (e) { setError((e as Error).message); }
  };
  return (
    <Card className="space-y-3 p-4">
      <h3 className="font-semibold text-slate-900">{base ? `New version of ${base.name}` : "Add your protocol"}</h3>
      <div className="flex flex-wrap gap-3 text-sm">
        <label className="flex flex-col gap-1">Name<input className={input} value={name} onChange={(e) => setName(e.target.value)} /></label>
        <label className="flex flex-col gap-1">Days with readings needed (of 14)<input type="number" min={3} max={14} className={`${input} w-24`} value={minDays} onChange={(e) => setMinDays(Number(e.target.value))} /></label>
        <label className="flex flex-col gap-1">Recheck after (days)<input type="number" min={7} max={120} className={`${input} w-24`} value={recheck} onChange={(e) => setRecheck(Number(e.target.value))} /></label>
      </div>
      {steps.map((s, i) => (
        <div key={i} className="space-y-2 rounded-lg border border-silver-200 p-3 text-sm">
          <div className="flex flex-wrap items-center gap-2">
            <input className={`${input} w-16`} value={s.id} onChange={(e) => set(i, { id: e.target.value })} aria-label="Step id" />
            <select className={`${input} min-w-[260px] flex-1`} value={s.when} onChange={(e) => set(i, { when: e.target.value })} aria-label="When it applies">
              {CONDITION_ORDER.map((c) => <option key={c} value={c}>{conditions[c]}</option>)}
            </select>
            <select className={input} value={s.draft} onChange={(e) => set(i, { draft: e.target.value as StepDraft["draft"] })} aria-label="Draft">
              {(Object.keys(DRAFT_LABEL) as StepDraft["draft"][]).map((k) => <option key={k} value={k}>{DRAFT_LABEL[k]}</option>)}
            </select>
            <button type="button" className="text-xs text-rose-700 underline" onClick={() => setSteps(steps.filter((_, j) => j !== i))}>Remove</button>
          </div>
          <textarea className={`${input} h-16 w-full`} placeholder="What your clinic does, as written in your protocol" value={s.do} onChange={(e) => set(i, { do: e.target.value })} />
          <input className={`${input} w-full`} placeholder="Options, separated by semicolons (e.g. thiazide; ACE inhibitor or ARB; CCB)" value={s.options} onChange={(e) => set(i, { options: e.target.value })} />
          <div className="flex flex-wrap gap-3 text-xs text-slate-600">
            <span>Guidelines this step relies on:</span>
            {guidelines.map((g) => (
              <label key={g.id} className="inline-flex items-center gap-1">
                <input type="checkbox" checked={s.cites.includes(g.id)} onChange={(e) => set(i, { cites: e.target.checked ? [...s.cites, g.id] : s.cites.filter((c) => c !== g.id) })} />
                {g.section} ({g.version_date.slice(0, 4)})
              </label>
            ))}
          </div>
        </div>
      ))}
      <ErrorNote message={error} />
      <div className="flex gap-2">
        <Button tone="secondary" onClick={() => setSteps([...steps, { id: String(steps.length + 1), when: "above_target_on_meds", do: "", options: "", draft: "visit_agenda", cites: [] }])}>Add step</Button>
        <Button disabled={!name.trim() || steps.some((s) => s.do.trim().length < 3)} onClick={save}>Save as draft</Button>
        <Button tone="secondary" onClick={onCancel}>Cancel</Button>
      </div>
    </Card>
  );
}
