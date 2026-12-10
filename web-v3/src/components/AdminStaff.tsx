"use client";

import React, { useCallback, useEffect, useState } from "react";
import { UserPlus } from "lucide-react";
import {
  AssessmentFormInfo, deactivateStaff, getAssessmentLibrary, getStaff, inviteStaff, reactivateStaff, resendStaffInvite,
  setAssessmentLibrary, StaffAccessRole, StaffMemberInfo, StaffRole, updateStaff,
} from "@/lib/herald";
import { Badge, Button, Card, ErrorNote } from "@/components/ui/kit";

const input = "rounded-lg border border-silver-200 bg-surface px-2.5 py-1.5 text-sm focus:border-sapphire-600 focus:outline-none";
const STATUS_TONE = { invited: "amber", active: "emerald", deactivated: "slate" } as const;

/** Invite staff, set their access role and alert duty, deactivate. Changes go to the clinic's sign-in service first. */
export function StaffAdmin() {
  const [data, setData] = useState<Awaited<ReturnType<typeof getStaff>> | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [form, setForm] = useState({ name: "", email: "", phone_e164: "", role: "clinician" as StaffAccessRole, duty_role: "clinician" as StaffRole });
  const load = useCallback(() => getStaff().then((d) => { setData(d); setError(null); }).catch((e) => setError((e as Error).message)), []);
  useEffect(() => { load(); }, [load]);
  const act = async (fn: () => Promise<unknown>, done?: string) => {
    try { await fn(); setNotice(done || null); setError(null); load(); } catch (e) { setError((e as Error).message); }
  };
  if (!data) return <ErrorNote message={error} />;
  return (
    <div className="space-y-4">
      <Card className="space-y-3 p-4">
        <h2 className="flex items-center gap-2 text-sm font-semibold text-slate-900"><UserPlus className="h-4 w-4" /> Invite a staff member</h2>
        <div className="flex flex-wrap items-end gap-2">
          <input className={input} placeholder="Full name" value={form.name} onChange={(e) => setForm({ ...form, name: e.target.value })} aria-label="Full name" />
          <input className={input} placeholder="Work email" type="email" value={form.email} onChange={(e) => setForm({ ...form, email: e.target.value })} aria-label="Email" />
          <input className={input} placeholder="Mobile (+1…) for urgent pages" value={form.phone_e164} onChange={(e) => setForm({ ...form, phone_e164: e.target.value })} aria-label="Mobile" />
          <select className={input} value={form.role} onChange={(e) => setForm({ ...form, role: e.target.value as StaffAccessRole })} aria-label="Access">
            {Object.entries(data.roles).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
          </select>
          <select className={input} value={form.duty_role} onChange={(e) => setForm({ ...form, duty_role: e.target.value as StaffRole })} aria-label="Alerts">
            {Object.entries(data.duty_roles).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
          </select>
          <Button disabled={!form.name || !form.email} onClick={() => act(async () => {
            const r = await inviteStaff({ ...form, phone_e164: form.phone_e164 || null });
            setForm({ ...form, name: "", email: "", phone_e164: "" });
            setNotice(r.message);
          })}>Invite</Button>
        </div>
        <p className="text-xs text-slate-500">{data.sign_in === "cognito" ? "They get an email with a temporary password and set up two-step sign-in on first use." : "Demo mode: staff are kept in Herald only; no email is sent."}</p>
      </Card>
      <ErrorNote message={error} />
      {notice && <p className="rounded-lg border border-emerald-200 bg-emerald-50 px-3 py-2 text-sm text-emerald-800">{notice}</p>}
      <Card className="overflow-hidden">
        <table className="w-full text-sm">
          <thead className="bg-canvas text-left text-xs uppercase tracking-wide text-slate-500">
            <tr><th className="px-4 py-2">Name</th><th className="px-4 py-2">Access</th><th className="px-4 py-2">Alerts</th><th className="px-4 py-2">Status</th><th className="px-4 py-2" /></tr>
          </thead>
          <tbody className="divide-y divide-silver-100">
            {data.staff.length === 0 && <tr><td colSpan={5} className="px-4 py-6 text-slate-500">No staff on the list yet.</td></tr>}
            {data.staff.map((m: StaffMemberInfo) => (
              <tr key={m.id} className={m.status === "deactivated" ? "opacity-60" : ""}>
                <td className="px-4 py-2"><p className="font-medium text-slate-900">{m.name}</p><p className="text-xs text-slate-500">{m.email}{m.phone_e164 ? ` · ${m.phone_e164}` : ""}</p></td>
                <td className="px-4 py-2">
                  <select className={input} value={m.role} disabled={m.status === "deactivated"} aria-label={`Access for ${m.name}`}
                    onChange={(e) => act(() => updateStaff(m.id, { role: e.target.value as StaffAccessRole }), `${m.name} is now ${data.roles[e.target.value]}.`)}>
                    {Object.entries(data.roles).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
                  </select>
                </td>
                <td className="px-4 py-2">
                  <select className={input} value={m.duty_role || ""} disabled={m.status === "deactivated"} aria-label={`Alerts for ${m.name}`}
                    onChange={(e) => act(() => updateStaff(m.id, { duty_role: e.target.value as StaffRole }))}>
                    {!m.duty_role && <option value="">None</option>}
                    {Object.entries(data.duty_roles).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
                  </select>
                </td>
                <td className="px-4 py-2"><Badge tone={STATUS_TONE[m.status]}>{m.status === "invited" ? "Invited" : m.status === "active" ? "Active" : "Deactivated"}</Badge></td>
                <td className="px-4 py-2 text-right">
                  {m.status === "invited" && data.sign_in === "cognito" && <Button tone="ghost" onClick={() => act(() => resendStaffInvite(m.id), "Invitation sent again.")}>Resend invite</Button>}
                  {m.status !== "deactivated"
                    ? <Button tone="ghost" onClick={() => { if (window.confirm(`Turn off ${m.name}'s access now? Their notes and history stay.`)) act(() => deactivateStaff(m.id), `${m.name} can no longer sign in.`); }}>Deactivate</Button>
                    : <Button tone="ghost" onClick={() => act(() => reactivateStaff(m.id), `${m.name} can sign in again.`)}>Reactivate</Button>}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </Card>
      <p className="text-xs text-slate-500">Access: admins manage the clinic and staff; clinicians and care coordinators see patients. Alerts: on call gets urgent BP pages and safety answers; care coordinators get BP trend pings; clinicians get the 7 AM worklist.</p>
    </div>
  );
}

/** Which questionnaires staff can send. Free-to-use instruments plus Herald's own forms. */
export function AssessmentLibraryAdmin() {
  const [library, setLibrary] = useState<AssessmentFormInfo[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  useEffect(() => { getAssessmentLibrary().then((r) => setLibrary(r.library)).catch((e) => setError((e as Error).message)); }, []);
  if (!library) return <ErrorNote message={error} />;
  const toggle = async (key: string) => {
    const next = library.map((f) => (f.key === key ? { ...f, enabled: !f.enabled } : f));
    try { setLibrary((await setAssessmentLibrary(next.filter((f) => f.enabled).map((f) => f.key))).library); }
    catch (e) { setError((e as Error).message); }
  };
  return (
    <Card className="p-4">
      <h2 className="text-sm font-semibold text-slate-900">Questionnaires your staff can send</h2>
      <p className="mt-1 text-sm text-slate-500">Turn off the ones your clinic doesn't use. Turning them all off brings every one back. Past results stay in patient records either way.</p>
      <ErrorNote message={error} />
      <ul className="mt-3 divide-y divide-silver-100">
        {library.map((f) => (
          <li key={f.key} className="flex items-start justify-between gap-4 py-3">
            <div>
              <p className="text-sm font-medium text-slate-900">{f.name} <span className="text-xs font-normal text-slate-500">· {f.category} · {f.minutes} min · {f.questions.length} questions</span></p>
              <p className="text-sm text-slate-600">{f.description}</p>
            </div>
            <label className="flex shrink-0 items-center gap-2 text-sm"><input type="checkbox" checked={Boolean(f.enabled)} onChange={() => toggle(f.key)} /> On</label>
          </li>
        ))}
      </ul>
    </Card>
  );
}
