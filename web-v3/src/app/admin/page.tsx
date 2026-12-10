"use client";

import React, { useCallback, useEffect, useState } from "react";
import { CheckCircle2, Save, Search, ShieldAlert, XCircle } from "lucide-react";
import {
  AuditEvent, BPAlertSettings, ClinicProfile, fmtDateTime, getAuditLog, getClinicProfile, getSecurityPosture,
  ReadinessCheck, saveClinicProfile,
} from "@/lib/herald";
import { Badge, Button, Card, ClinicShell, Empty, ErrorNote } from "@/components/ui/kit";
import { AssessmentLibraryAdmin, StaffAdmin } from "@/components/AdminStaff";
import { ProtocolAdmin } from "@/components/AgentPanel";
import { LabFeedsAdmin } from "@/components/LabFeedsAdmin";

type Tab = "clinic" | "staff" | "assessments" | "protocol" | "labs" | "access" | "security";

const DEVICES = [
  { id: "apple", label: "Apple Watch / Apple Health" }, { id: "whoop", label: "WHOOP" }, { id: "oura", label: "Oura" },
  { id: "garmin", label: "Garmin" }, { id: "withings", label: "Withings" }, { id: "fitbit", label: "Fitbit" },
  { id: "google", label: "Health Connect (Android)" }, { id: "samsung", label: "Samsung Health" },
];

const BP_FIELDS: { key: keyof BPAlertSettings; label: string; unit: string; fallback: number; step?: number }[] = [
  { key: "goal_systolic", label: "Home BP goal for patients, systolic under", unit: "mmHg", fallback: 130 },
  { key: "goal_diastolic", label: "and diastolic under", unit: "mmHg", fallback: 80 },
  { key: "urgent_systolic", label: "Page on-call at systolic", unit: "mmHg", fallback: 180 },
  { key: "urgent_diastolic", label: "or diastolic", unit: "mmHg", fallback: 120 },
  { key: "elevated_mean_systolic", label: "14-day average flag, systolic", unit: "mmHg", fallback: 130 },
  { key: "elevated_mean_diastolic", label: "14-day average flag, diastolic", unit: "mmHg", fallback: 80 },
  { key: "trend_window_days", label: "Trend window", unit: "days", fallback: 14 },
  { key: "trend_min_days", label: "Days with readings needed", unit: "days", fallback: 6 },
  { key: "rising_slope_mmhg_per_day", label: "Rising slope", unit: "mmHg/day", fallback: 0.5, step: 0.1 },
  { key: "rising_half_delta_mmhg", label: "Week 2 above week 1 by", unit: "mmHg", fallback: 5 },
];

export default function AdminPage() {
  const [tab, setTab] = useState<Tab>("clinic");
  useEffect(() => {
    const t = new URLSearchParams(window.location.search).get("tab") as Tab | null;
    if (t && ["clinic", "staff", "assessments", "protocol", "labs", "access", "security"].includes(t)) setTab(t);
  }, []);
  const tabs: { id: Tab; label: string }[] = [
    { id: "clinic", label: "Clinic network" }, { id: "staff", label: "Staff" }, { id: "assessments", label: "Assessments" }, { id: "protocol", label: "Protocol" }, { id: "labs", label: "Lab feeds" }, { id: "access", label: "Access log" }, { id: "security", label: "Security readiness" },
  ];
  return (
    <ClinicShell title="Clinic administration" subtitle="Branding, devices and alert thresholds for this clinic, plus who accessed patient data.">
      <div className="mb-4 inline-flex rounded-lg border border-silver-200 bg-surface p-1">
        {tabs.map((t) => (
          <button key={t.id} onClick={() => setTab(t.id)}
            className={`rounded-md px-3 py-1.5 text-sm ${tab === t.id ? "bg-sapphire-50 font-medium text-sapphire-800" : "text-slate-600 hover:text-slate-900"}`}>
            {t.label}
          </button>
        ))}
      </div>
      {tab === "clinic" && <ClinicSettings />}
      {tab === "staff" && <StaffAdmin />}
      {tab === "assessments" && <AssessmentLibraryAdmin />}
      {tab === "protocol" && <ProtocolAdmin />}
      {tab === "labs" && <LabFeedsAdmin />}
      {tab === "access" && <AccessLog />}
      {tab === "security" && <Security />}
    </ClinicShell>
  );
}

function Field({ label, children }: { label: string; children: React.ReactNode }) {
  return <label className="block text-sm"><span className="font-medium text-slate-900">{label}</span><div className="mt-1">{children}</div></label>;
}
const input = "w-full rounded-lg border border-silver-200 px-3 py-2 text-sm focus:border-sapphire-600 focus:outline-none";

function ClinicSettings() {
  const [p, setP] = useState<ClinicProfile | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [saved, setSaved] = useState(false);
  useEffect(() => { getClinicProfile().then(setP).catch((e) => setError((e as Error).message)); }, []);
  if (!p) return error ? <Card className="p-6"><ErrorNote message={error} /></Card> : null;

  const bp = p.bp_alert_config || {};
  const setBp = (key: keyof BPAlertSettings, raw: string) => {
    const next = { ...bp };
    if (raw === "") delete next[key]; else next[key] = Number(raw);
    setP({ ...p, bp_alert_config: next });
  };
  const toggleDevice = (id: string) => setP({
    ...p, enabled_providers: p.enabled_providers.includes(id) ? p.enabled_providers.filter((d) => d !== id) : [...p.enabled_providers, id],
  });
  const save = async () => {
    setSaved(false);
    try {
      setP(await saveClinicProfile({
        display_name: p.display_name, short_name: p.short_name, accent_color: p.accent_color,
        logo_url: p.logo_url || null, support_phone_e164: p.support_phone_e164 || null, timezone: p.timezone,
        enabled_providers: p.enabled_providers, bp_alert_config: p.bp_alert_config,
      }));
      setSaved(true); setError(null);
    } catch (e) { setError((e as Error).message); }
  };

  return (
    <div className="grid gap-4 lg:grid-cols-2">
      <Card className="space-y-4 p-6">
        <div className="flex items-center justify-between">
          <h2 className="text-sm font-semibold text-slate-900">Clinic network</h2>
          <Badge tone={p.status === "active" ? "emerald" : "amber"}>{p.status}</Badge>
        </div>
        <p className="text-xs text-slate-500">{p.clinic_id} · {p.public_url} · plan {p.plan.replaceAll("_", " ")}</p>
        <Field label="Clinic name"><input className={input} value={p.display_name} onChange={(e) => setP({ ...p, display_name: e.target.value })} /></Field>
        <div className="grid gap-4 sm:grid-cols-2">
          <Field label="Short name"><input className={input} value={p.short_name} onChange={(e) => setP({ ...p, short_name: e.target.value })} /></Field>
          <Field label="Time zone"><input className={input} value={p.timezone} onChange={(e) => setP({ ...p, timezone: e.target.value })} /></Field>
          <Field label="Accent colour">
            <div className="flex items-center gap-2">
              <input type="color" value={p.accent_color} onChange={(e) => setP({ ...p, accent_color: e.target.value })} className="h-9 w-12 rounded border border-silver-200" />
              <input className={input} value={p.accent_color} onChange={(e) => setP({ ...p, accent_color: e.target.value })} />
            </div>
          </Field>
          <Field label="Clinic phone for patients"><input className={input} placeholder="+15555550123" value={p.support_phone_e164 || ""} onChange={(e) => setP({ ...p, support_phone_e164: e.target.value })} /></Field>
        </div>
        <Field label="Logo URL (https)"><input className={input} value={p.logo_url || ""} onChange={(e) => setP({ ...p, logo_url: e.target.value })} /></Field>
        <fieldset>
          <legend className="text-sm font-medium text-slate-900">Devices patients can connect</legend>
          <p className="text-xs text-slate-500">Leave all unchecked to offer every device this network supports.</p>
          <div className="mt-2 grid gap-2 sm:grid-cols-2">
            {DEVICES.map((d) => (
              <label key={d.id} className={`flex cursor-pointer items-center gap-2 rounded-lg border px-3 py-2 text-sm ${p.enabled_providers.includes(d.id) ? "border-sapphire-600 bg-sapphire-50 text-sapphire-800" : "border-silver-200 text-slate-700"}`}>
                <input type="checkbox" checked={p.enabled_providers.includes(d.id)} onChange={() => toggleDevice(d.id)} /> {d.label}
              </label>
            ))}
          </div>
        </fieldset>
      </Card>
      <Card className="space-y-4 p-6">
        <h2 className="text-sm font-semibold text-slate-900">Blood pressure alert thresholds</h2>
        <p className="text-xs text-slate-500">Blank fields use Herald defaults (American Heart Association categories). Values outside safe ranges are refused.</p>
        <div className="grid gap-4 sm:grid-cols-2">
          {BP_FIELDS.map((f) => (
            <Field key={f.key} label={f.label}>
              <div className="flex items-center gap-2">
                <input type="number" step={f.step ?? 1} className={input} placeholder={String(f.fallback)}
                  value={bp[f.key] ?? ""} onChange={(e) => setBp(f.key, e.target.value)} />
                <span className="w-20 text-xs text-slate-500">{f.unit}</span>
              </div>
            </Field>
          ))}
        </div>
        <ErrorNote message={error} />
        <div className="flex items-center gap-3 pt-2">
          <Button onClick={save}><Save className="h-4 w-4" /> Save clinic settings</Button>
          {saved && <span className="text-sm text-emerald-700">Saved.</span>}
        </div>
      </Card>
    </div>
  );
}

function AccessLog() {
  const [events, setEvents] = useState<AuditEvent[] | null>(null);
  const [patient, setPatient] = useState("");
  const [error, setError] = useState<string | null>(null);
  const load = useCallback((pid?: string) => {
    getAuditLog(pid).then((r) => { setEvents(r.events); setError(null); }).catch((e) => setError((e as Error).message));
  }, []);
  useEffect(() => { load(); }, [load]);
  return (
    <Card className="overflow-hidden">
      <form className="flex flex-wrap items-center gap-2 border-b border-silver-200 p-4" onSubmit={(e) => { e.preventDefault(); load(patient.trim() || undefined); }}>
        <input className={`${input} max-w-sm`} placeholder="Filter by patient ID" value={patient} onChange={(e) => setPatient(e.target.value)} />
        <Button type="submit" tone="secondary"><Search className="h-4 w-4" /> Show access</Button>
        <span className="text-xs text-slate-500">Every request that can reach patient data is recorded: who, which page or API, which patient, and the result. Readings and message text are never logged.</span>
      </form>
      <ErrorNote message={error} />
      {events && events.length === 0 && <Empty title="No access recorded yet" body="The log fills as staff and patients use Herald. It is off in demo mode unless WINSLOW_AUDIT_LOG=true." />}
      {events && events.length > 0 && (
        <div className="overflow-x-auto">
          <table className="w-full text-sm">
            <thead className="bg-silver-50 text-left text-xs uppercase tracking-wide text-slate-500">
              <tr><th className="px-4 py-2">When</th><th className="px-4 py-2">Who</th><th className="px-4 py-2">Action</th><th className="px-4 py-2">Patient</th><th className="px-4 py-2">Result</th></tr>
            </thead>
            <tbody className="divide-y divide-silver-100">
              {events.map((e) => (
                <tr key={e.request_id}>
                  <td className="whitespace-nowrap px-4 py-2 text-slate-600">{fmtDateTime(e.at)}</td>
                  <td className="px-4 py-2"><span className="font-medium text-slate-900">{e.actor_id || e.actor_type}</span> <span className="text-xs text-slate-500">{e.actor_role || e.actor_type}</span></td>
                  <td className="px-4 py-2 font-mono text-xs text-slate-700">{e.method} {e.route}</td>
                  <td className="px-4 py-2 font-mono text-xs text-slate-600">{e.patient_id ? e.patient_id.slice(0, 8) : "—"}</td>
                  <td className="px-4 py-2"><Badge tone={e.status_code < 400 ? "emerald" : e.status_code < 500 ? "amber" : "rose"}>{e.status_code}</Badge></td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </Card>
  );
}

function Security() {
  const [state, setState] = useState<{ ready: boolean; checks: ReadinessCheck[] } | null>(null);
  const [error, setError] = useState<string | null>(null);
  useEffect(() => { getSecurityPosture().then(setState).catch((e) => setError((e as Error).message)); }, []);
  if (!state) return <ErrorNote message={error} />;
  return (
    <Card className="p-6">
      <div className="mb-4 flex items-center gap-3">
        {state.ready ? <CheckCircle2 className="h-6 w-6 text-emerald-600" /> : <ShieldAlert className="h-6 w-6 text-amber-600" />}
        <div>
          <h2 className="text-sm font-semibold text-slate-900">{state.ready ? "Ready for real patient data" : "Not ready for real patient data"}</h2>
          <p className="text-xs text-slate-500">Production refuses to start until every required check passes.</p>
        </div>
      </div>
      <ul className="divide-y divide-silver-100">
        {state.checks.map((c) => (
          <li key={c.check} className="flex gap-3 py-2.5">
            {c.ok ? <CheckCircle2 className="mt-0.5 h-4 w-4 shrink-0 text-emerald-600" /> : <XCircle className={`mt-0.5 h-4 w-4 shrink-0 ${c.severity === "required" ? "text-rose-600" : "text-amber-500"}`} />}
            <div>
              <p className="text-sm font-medium text-slate-900">{c.check} {!c.ok && c.severity === "recommended" && <Badge tone="amber">recommended</Badge>}</p>
              <p className="text-xs text-slate-500">{c.detail}</p>
            </div>
          </li>
        ))}
      </ul>
    </Card>
  );
}
